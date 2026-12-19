# CrashGrid

Crowd-sourced, winter-aware highway accident detection and warning, using smartphones and AWS.

> Experimental prototype, not a certified safety system. Alerts say "possible accident".
> Always contact local emergency services yourself.

## Status

| Part | State |
|---|---|
| Crash gate, risk score, corroboration | Unit-tested |
| API routes | All 11 tested against the moto emulator (Location Service calls are stubbed) |
| Incident workflow Lambdas | Tested against in-memory fakes, not against AWS |
| CDK stack | Type-checks and synthesizes, not yet deployed |
| Dashboard | Builds; runs on sample data without a backend |
| Android app | Written, never compiled or run on a device |
| Classifier | Trains on simulated data only; SageMaker deploy untested |

## Architecture

Phone gate -> 30 s "I'm OK" -> API Gateway (Cognito JWT) -> API Lambda -> DynamoDB + EventBridge
-> Step Functions (classify, corroborate, summary + geofence, notify, update).
Location pings -> Location Service tracker -> geofence ENTER -> driver-alert Lambda.
Every 10 minutes: Open-Meteo weather + crowd speeds -> risk score -> advisory geofences.

The API is Python on Lambda (not Spring Boot on Fargate). The map uses Leaflet with OpenStreetMap tiles.

## Run without AWS

    python3 -m unittest
    # API route tests are skipped unless these are installed (use a virtualenv):
    pip install boto3 'moto[dynamodb,s3,sns,events]' requests
    python3 -m simulator.crash_replay
    cd dashboard && npm install && npm run dev

## Deploy

Needs the AWS CLI with credentials and Node 18+.

    cd infra
    npm install
    npx cdk bootstrap
    npx cdk deploy

Settings are in `infra/cdk.json`: `watchPoints` (lat/lng to score for weather), `bedrockModelId`
(empty = template text), `sagemakerEndpoint` (empty = rule score), `platformAppArn` (optional push).

Create an authority account (use the `UserPoolId` output):

    aws cognito-idp admin-create-user --user-pool-id POOL --username EMAIL --message-action SUPPRESS
    aws cognito-idp admin-set-user-password --user-pool-id POOL --username EMAIL --password 'PASSWORD' --permanent
    aws cognito-idp admin-add-user-to-group --user-pool-id POOL --username EMAIL --group-name authority

- Dashboard: copy `dashboard/.env.example` to `.env` and fill it in.
- Android: fill `CG_API`, `CG_REGION`, `CG_CLIENT_ID` in `android-app/gradle.properties`, open in
  Android Studio, run on a physical phone.
- Emergency contacts: `PUT /contacts {"emails": [...]}`; each must click the SNS confirmation email.

## Demo

With `CG_API` and `CG_TOKEN` (a Cognito ID token) set:

    python3 -m simulator.live crash      # report a crash
    python3 -m simulator.live drive      # second user (different token) approaches it
    python3 -m simulator.live cancel     # "I'm OK"
    aws lambda invoke --function-name RISKFN --cli-binary-format raw-in-base64-out \
      --payload '{"override":{"visibility_m":40}}' out.json    # simulated fog

The next scheduled run replaces simulated fog with real weather.

## Classifier (optional)

    cd ml && pip install -r requirements.txt
    python train_classifier.py
    python deploy_endpoint.py ROLE_ARN   # needs scikit-learn 1.4 / Python <= 3.12

## Changes from the original design

- Severe fog or ice floors the risk score at 70. With the weights alone, the worst fog scores 35 (Low).
- A free fall rejects an event only if the vehicle did not also decelerate.

## Known gaps

- A stationary car hit from behind is not detected on its phone (30 km/h minimum speed).
- The phone gate does not yet lower its threshold in high-risk cells (the Python reference does).
- Alerts reach the app through ping responses; no SMS, and no direction-of-travel filtering.
- No per-user rate limit (only API-wide throttling); no Amplify hosting config.
