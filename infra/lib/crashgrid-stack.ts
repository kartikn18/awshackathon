import * as path from 'path';
import { CfnOutput, Duration, RemovalPolicy, Stack, StackProps } from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as apigw from 'aws-cdk-lib/aws-apigatewayv2';
import { HttpJwtAuthorizer } from 'aws-cdk-lib/aws-apigatewayv2-authorizers';
import { HttpLambdaIntegration } from 'aws-cdk-lib/aws-apigatewayv2-integrations';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as ddb from 'aws-cdk-lib/aws-dynamodb';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as location from 'aws-cdk-lib/aws-location';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as sfn from 'aws-cdk-lib/aws-stepfunctions';

export class CrashGridStack extends Stack {
  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);
    const ctx = (k: string) => this.node.tryGetContext(k) ?? '';
    const str = (name: string) => ({ name, type: ddb.AttributeType.STRING });

    const table = (name: string, pk: string, sk?: string, ttl?: boolean) =>
      new ddb.Table(this, name, {
        partitionKey: str(pk),
        sortKey: sk ? (sk === 'updatedAt' ? { name: sk, type: ddb.AttributeType.NUMBER } : str(sk)) : undefined,
        billingMode: ddb.BillingMode.PAY_PER_REQUEST,
        encryption: ddb.TableEncryption.AWS_MANAGED,
        timeToLiveAttribute: ttl ? 'ttl' : undefined,
        removalPolicy: RemovalPolicy.DESTROY, // prototype
      });
    const tables = {
      users: table('Users', 'userId'),
      devices: table('Devices', 'userId', 'deviceId'),
      journeys: table('Journeys', 'userId', 'journeyId', true),
      incidents: table('Incidents', 'incidentId'),
      riskcells: table('RiskCells', 'geohash6', 'updatedAt', true),
      pings: table('Pings', 'geohash6', 'sampleId', true),
    };
    tables.incidents.addGlobalSecondaryIndex({
      indexName: 'byCell', partitionKey: str('geohash6'),
      sortKey: { name: 'createdAt', type: ddb.AttributeType.NUMBER },
    });

    const evidence = new s3.Bucket(this, 'Evidence', {
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      lifecycleRules: [{ expiration: Duration.days(30) }],
    });
    const contacts = new sns.Topic(this, 'Contacts');
    const bus = new events.EventBus(this, 'Bus');
    const geofences = new location.CfnGeofenceCollection(this, 'Geofences', { collectionName: `${this.stackName}-fences` });
    const tracker = new location.CfnTracker(this, 'Tracker', { trackerName: `${this.stackName}-drivers` });
    new location.CfnTrackerConsumer(this, 'TrackerConsumer', {
      trackerName: tracker.trackerName, consumerArn: geofences.attrCollectionArn,
    }).addDependency(tracker);

    const env: Record<string, string> = {
      EVENT_BUS: bus.eventBusName,
      EVIDENCE_BUCKET: evidence.bucketName,
      CONTACT_TOPIC: contacts.topicArn,
      GEOFENCES: geofences.collectionName,
      TRACKER_NAME: tracker.trackerName,
      WATCH_POINTS: JSON.stringify(ctx('watchPoints')),
      BEDROCK_MODEL_ID: ctx('bedrockModelId'),
      SAGEMAKER_ENDPOINT: ctx('sagemakerEndpoint'),
      PLATFORM_APP_ARN: ctx('platformAppArn'),
    };
    for (const [k, t] of Object.entries(tables)) env[`TABLE_${k.toUpperCase()}`] = t.tableName;

    const code = lambda.Code.fromAsset(path.join(__dirname, '../../lambdas'), { exclude: ['**/__pycache__'] });
    const fn = (name: string, handler: string, timeout = 15) =>
      new lambda.Function(this, name, {
        code, handler, environment: env, runtime: lambda.Runtime.PYTHON_3_12,
        timeout: Duration.seconds(timeout), memorySize: 256,
      });
    const api = fn('Api', 'api.handler.handler');
    const classify = fn('Classify', 'classify.handler.handler');
    const corroborate = fn('Corroborate', 'corroborate.corroborate.handler');
    const summary = fn('Summary', 'bedrock_summary.handler.handler', 30);
    const geofence = fn('Geofence', 'geofence.handler.handler');
    const notify = fn('Notify', 'notify.handler.handler');
    const update = fn('UpdateIncident', 'update_incident.handler.handler');
    const driverAlert = fn('DriverAlert', 'driver_alert.handler.handler');
    const risk = fn('WeatherRisk', 'weather_risk.handler.handler', 120);

    // Least privilege, per function.
    for (const t of [tables.users, tables.devices, tables.journeys, tables.incidents, tables.pings]) t.grantReadWriteData(api);
    tables.riskcells.grantReadData(api);
    evidence.grantPut(api);
    bus.grantPutEventsTo(api);
    tables.incidents.grantReadData(corroborate);
    tables.incidents.grantReadData(notify);
    tables.incidents.grantReadWriteData(update);
    tables.incidents.grantReadData(driverAlert);
    tables.riskcells.grantReadData(driverAlert);
    tables.users.grantReadWriteData(driverAlert);
    tables.devices.grantReadData(driverAlert);
    tables.riskcells.grantReadWriteData(risk);
    tables.pings.grantReadData(risk);
    tables.incidents.grantReadData(risk);
    contacts.grantPublish(notify);
    const allow = (f: lambda.Function, actions: string[], resources: string[]) =>
      f.addToRolePolicy(new iam.PolicyStatement({ actions, resources }));
    allow(api, ['geo:BatchUpdateDevicePosition'], [tracker.attrTrackerArn]);
    for (const f of [api, notify, risk]) allow(f, ['geo:BatchDeleteGeofence'], [geofences.attrCollectionArn]);
    for (const f of [geofence, risk]) allow(f, ['geo:PutGeofence'], [geofences.attrCollectionArn]);
    allow(api, ['sns:Subscribe'], [contacts.topicArn]);
    if (ctx('platformAppArn')) {
      allow(api, ['sns:CreatePlatformEndpoint'], [ctx('platformAppArn')]);
      allow(driverAlert, ['sns:Publish'], [this.formatArn({ service: 'sns', resource: 'endpoint', resourceName: '*' })]);
    }
    if (ctx('bedrockModelId')) allow(summary, ['bedrock:InvokeModel'], ['arn:aws:bedrock:*::foundation-model/*',
      this.formatArn({ service: 'bedrock', resource: 'inference-profile', resourceName: '*' })]);
    if (ctx('sagemakerEndpoint')) allow(classify, ['sagemaker:InvokeEndpoint'],
      [this.formatArn({ service: 'sagemaker', resource: 'endpoint', resourceName: ctx('sagemakerEndpoint') })]);

    const workflow = new sfn.StateMachine(this, 'IncidentWorkflow', {
      definitionBody: sfn.DefinitionBody.fromFile(path.join(__dirname, '../../workflows/incident-workflow.asl.json')),
      definitionSubstitutions: {
        ClassifyArn: classify.functionArn, CorroborateArn: corroborate.functionArn,
        SummaryArn: summary.functionArn, GeofenceArn: geofence.functionArn,
        NotifyArn: notify.functionArn, UpdateArn: update.functionArn,
      },
      timeout: Duration.minutes(2),
    });
    for (const f of [classify, corroborate, summary, geofence, notify, update]) f.grantInvoke(workflow);

    new events.Rule(this, 'OnIncident', {
      eventBus: bus,
      eventPattern: { source: ['crashgrid.api'], detailType: ['IncidentCreated'] },
      targets: [new targets.SfnStateMachine(workflow, { input: events.RuleTargetInput.fromEventPath('$.detail') })],
    });
    // Location Service publishes geofence events to the default bus.
    new events.Rule(this, 'OnGeofence', {
      eventPattern: { source: ['aws.geo'], detailType: ['Location Geofence Event'],
        resources: [geofences.attrCollectionArn], detail: { EventType: ['ENTER'] } },
      targets: [new targets.LambdaFunction(driverAlert)],
    });
    new events.Rule(this, 'RiskSchedule', {
      schedule: events.Schedule.rate(Duration.minutes(10)),
      targets: [new targets.LambdaFunction(risk)],
    });
    new cloudwatch.Alarm(this, 'WorkflowFailed', {
      metric: workflow.metricFailed(), threshold: 1, evaluationPeriods: 1,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });

    const pool = new cognito.UserPool(this, 'Users_', {
      selfSignUpEnabled: true, signInAliases: { email: true }, autoVerify: { email: true },
      removalPolicy: RemovalPolicy.DESTROY,
    });
    for (const groupName of ['driver', 'authority']) {
      new cognito.CfnUserPoolGroup(this, `Group-${groupName}`, { userPoolId: pool.userPoolId, groupName });
    }
    const client = pool.addClient('App', { authFlows: { userSrp: true, userPassword: true } });

    const http = new apigw.HttpApi(this, 'Http', {
      corsPreflight: { allowOrigins: ['*'], allowHeaders: ['authorization', 'content-type'],
        allowMethods: [apigw.CorsHttpMethod.ANY] },
      defaultAuthorizer: new HttpJwtAuthorizer('Jwt',
        `https://cognito-idp.${this.region}.amazonaws.com/${pool.userPoolId}`,
        { jwtAudience: [client.userPoolClientId] }),
    });
    const integration = new HttpLambdaIntegration('ApiFn', api);
    const M = apigw.HttpMethod;
    for (const [method, p] of [
      [M.POST, '/journeys'], [M.POST, '/journeys/{id}/pings'], [M.PUT, '/journeys/{id}/end'],
      [M.POST, '/incidents'], [M.POST, '/incidents/{id}/cancel'], [M.GET, '/incidents'],
      [M.PATCH, '/incidents/{id}/status'], [M.GET, '/risk-cells'], [M.GET, '/analytics/hotspots'],
      [M.POST, '/devices'], [M.PUT, '/contacts'],
    ] as const) http.addRoutes({ path: p, methods: [method], integration });
    const stage = http.defaultStage!.node.defaultChild as apigw.CfnStage;
    stage.defaultRouteSettings = { throttlingRateLimit: 50, throttlingBurstLimit: 100 };

    for (const [k, v] of Object.entries({
      ApiUrl: http.apiEndpoint, UserPoolId: pool.userPoolId, ClientId: client.userPoolClientId,
      RiskFunction: risk.functionName, StateMachineArn: workflow.stateMachineArn,
    })) new CfnOutput(this, k, { value: v });
  }
}
