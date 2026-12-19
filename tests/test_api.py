"""Every HTTP route against moto (emulated DynamoDB, S3, SNS, EventBridge).

Needs: pip install boto3 'moto[dynamodb,s3,sns,events]' requests
Location Service is not emulated: its calls are recorded and their parameters
checked against the real AWS request model. JWT checks belong to API Gateway and
are not covered here.
"""
import json
import os
import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from tests import fakes  # noqa: F401  (puts lambdas/ on sys.path)
from api import handler as api
from common import aws

try:
    import boto3
    import requests
    from botocore.validate import validate_parameters
    from moto import mock_aws
except ImportError:
    mock_aws = None

REAL_TABLE, REAL_CLIENT = aws.table, aws.client
TABLES = {"users": ("userId",), "devices": ("userId", "deviceId"), "journeys": ("userId", "journeyId"),
          "incidents": ("incidentId",), "riskcells": ("geohash6", "updatedAt"),
          "pings": ("geohash6", "sampleId")}
NUMERIC = {"updatedAt", "createdAt"}
FEATURES = {"peak_accel_g": 5.8, "speed_before_kmph": 82, "speed_after_kmph": 3,
            "gyro_peak_dps": 410, "stationary_s": 14, "free_fall_detected": False}
HERE = {"lat": 28.4595, "lng": 77.0266, "accuracy_m": 8}


@unittest.skipUnless(mock_aws, "moto is not installed")
class Api(unittest.TestCase):
    def setUp(self):
        mock = mock_aws()
        mock.start()
        self.addCleanup(mock.stop)
        os.environ.update(AWS_REGION="ap-south-1", AWS_DEFAULT_REGION="ap-south-1",
                          AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
                          TRACKER_NAME="tracker", GEOFENCES="fences", EVENT_BUS="bus",
                          EVIDENCE_BUCKET="evidence-test")
        os.environ.pop("PLATFORM_APP_ARN", None)
        db = boto3.client("dynamodb")
        for name, keys in TABLES.items():
            os.environ[f"TABLE_{name.upper()}"] = name
            attrs = set(keys) | ({"geohash6", "createdAt"} if name == "incidents" else set())
            extra = {}
            if name == "incidents":
                extra["GlobalSecondaryIndexes"] = [{"IndexName": "byCell", "Projection": {"ProjectionType": "ALL"},
                    "KeySchema": [{"AttributeName": "geohash6", "KeyType": "HASH"},
                                  {"AttributeName": "createdAt", "KeyType": "RANGE"}]}]
            db.create_table(
                TableName=name, BillingMode="PAY_PER_REQUEST",
                AttributeDefinitions=[{"AttributeName": a, "AttributeType": "N" if a in NUMERIC else "S"} for a in attrs],
                KeySchema=[{"AttributeName": k, "KeyType": t} for k, t in zip(keys, ("HASH", "RANGE"))],
                **extra)
        boto3.client("s3").create_bucket(Bucket="evidence-test",
                                         CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        boto3.client("events").create_event_bus(Name="bus")
        os.environ["CONTACT_TOPIC"] = boto3.client("sns").create_topic(Name="contacts")["TopicArn"]

        REAL_TABLE.cache_clear()
        REAL_CLIENT.cache_clear()
        model = boto3.client("location").meta.service_model
        self.location = MagicMock()
        for method, operation in (("batch_update_device_position", "BatchUpdateDevicePosition"),
                                  ("batch_delete_geofence", "BatchDeleteGeofence")):
            shape = model.operation_model(operation).input_shape
            getattr(self.location, method).side_effect = lambda _s=shape, **kw: validate_parameters(kw, _s)
        aws.table = REAL_TABLE
        aws.client = lambda name: self.location if name == "location" else REAL_CLIENT(name)

    def call(self, route, user="driver-a", body=None, item_id=None, groups=None, query=None, raw=None):
        claims = {"sub": user, **({"cognito:groups": groups} if groups else {})}
        r = api.handler({"routeKey": route, "body": raw if raw is not None else json.dumps(body or {}),
                         "pathParameters": {"id": item_id} if item_id else None,
                         "queryStringParameters": query,
                         "requestContext": {"authorizer": {"jwt": {"claims": claims}}}})
        return r["statusCode"], json.loads(r["body"])

    def authority(self, route, **kw):
        return self.call(route, "police", groups="[authority]", **kw)

    def journey(self, user="driver-a"):
        code, r = self.call("POST /journeys", user)
        self.assertEqual(code, 200, r)
        return r["journeyId"]

    def incident(self, user="driver-a"):
        code, r = self.call("POST /incidents", user, {
            "journeyId": self.journey(user), "location": HERE, "features": FEATURES})
        self.assertEqual(code, 200, r)
        return r

    def status_of(self, incident_id):
        return aws.get_incident(incident_id)["status"]

    def test_journey_start_ping_end(self):
        j = self.journey()
        ping = {"lat": 28.46, "lng": 77.02, "speed_kmph": 62.5}
        self.assertEqual(self.call("POST /journeys/{id}/pings", body=ping, item_id=j), (200, {"alert": None}))
        self.location.batch_update_device_position.assert_called_once()
        self.assertEqual(self.call("POST /journeys/{id}/pings", "other", ping, j)[0], 404)
        self.assertEqual(self.call("POST /journeys/{id}/pings", body={**ping, "lat": 91}, item_id=j)[0], 400)
        self.assertEqual(self.call("PUT /journeys/{id}/end", "other", item_id=j)[0], 404)
        self.assertEqual(self.call("PUT /journeys/{id}/end", item_id=j), (200, {"ended": j}))
        self.assertEqual(self.call("POST /journeys/{id}/pings", body=ping, item_id=j)[0], 409)

    def test_create_incident_and_upload_evidence(self):
        r = self.incident()
        self.assertEqual(self.status_of(r["incidentId"]), "reported")
        self.assertEqual(requests.put(r["evidenceUploadUrl"], data=b"window").status_code, 200)
        self.assertIn("X-Amz-Signature", r["evidenceUploadUrl"])

    def test_create_incident_rejects_bad_input(self):
        good = {"journeyId": self.journey(), "location": HERE, "features": FEATURES}
        for name, body, expected in (
                ("no location", {**good, "location": None}, 400),
                ("no features", {**good, "features": None}, 400),
                ("text number", {**good, "features": {**FEATURES, "peak_accel_g": "5"}}, 400),
                ("no journey", {k: v for k, v in good.items() if k != "journeyId"}, 400),
                ("unknown journey", {**good, "journeyId": "j_nope"}, 404)):
            with self.subTest(name):
                self.assertEqual(self.call("POST /incidents", body=body)[0], expected)
        for raw in ("{", "[1]"):
            self.assertEqual(self.call("POST /incidents", raw=raw)[0], 400)

    def test_cancel(self):
        i = self.incident()["incidentId"]
        self.assertEqual(self.call("POST /incidents/{id}/cancel", "other", item_id=i)[0], 404)
        self.assertEqual(self.call("POST /incidents/{id}/cancel", item_id=i), (200, {"status": "cancelled"}))
        self.assertEqual(self.status_of(i), "cancelled")

    def test_list_and_update_status(self):
        i = self.incident()["incidentId"]
        self.assertEqual(self.call("GET /incidents")[0], 403)
        for query, count in ((None, 1), ({"status": "resolved"}, 0),
                             ({"bbox": "77,28,78,29"}, 1), ({"bbox": "0,0,1,1"}, 0)):
            code, r = self.authority("GET /incidents", query=query)
            self.assertEqual((code, len(r["incidents"])), (200, count), query)
        self.assertEqual(self.authority("GET /incidents", query={"bbox": "x"})[0], 400)

        patch = "PATCH /incidents/{id}/status"
        self.assertEqual(self.call(patch, body={"status": "resolved"}, item_id=i)[0], 403)
        self.assertEqual(self.authority(patch, body={"status": "bogus"}, item_id=i)[0], 400)
        self.assertEqual(self.authority(patch, body={"status": "resolved"}, item_id="i_nope")[0], 404)
        for status in api.STATUSES[1:]:
            self.assertEqual(self.authority(patch, body={"status": status}, item_id=i)[0], 200)
            self.assertEqual(self.status_of(i), status)

    def test_cancelled_incident_cannot_be_reopened(self):
        i = self.incident()["incidentId"]
        self.call("POST /incidents/{id}/cancel", item_id=i)
        code, _ = self.authority("PATCH /incidents/{id}/status", body={"status": "acknowledged"}, item_id=i)
        self.assertEqual((code, self.status_of(i)), (409, "cancelled"))

    def test_risk_cells_latest_per_cell_and_bbox(self):
        for at, value in ((1, 10), (2, 75)):
            aws.table("riskcells").put_item(Item=aws.to_ddb(
                {"geohash6": "ttnyd1", "updatedAt": at, "lat": 28.4, "lng": 77.0, "score": value}))
        code, r = self.call("GET /risk-cells")
        self.assertEqual((code, [c["score"] for c in r["cells"]]), (200, [75]))
        self.assertEqual(self.call("GET /risk-cells", query={"bbox": "0,0,1,1"}), (200, {"cells": []}))
        self.assertEqual(self.call("GET /risk-cells", query={"bbox": "1,2"})[0], 400)

    def test_hotspots(self):
        self.incident("driver-a")
        self.incident("driver-b")
        self.assertEqual(self.call("GET /analytics/hotspots")[0], 403)
        code, r = self.authority("GET /analytics/hotspots")
        self.assertEqual((code, r["hotspots"][0]["count"]), (200, 2))

    def test_register_device(self):
        self.assertEqual(self.call("POST /devices", body={"token": "t"})[0], 501)
        os.environ["PLATFORM_APP_ARN"] = boto3.client("sns").create_platform_application(
            Name="app", Platform="GCM", Attributes={"PlatformCredential": "x"})["PlatformApplicationArn"]
        self.assertEqual(self.call("POST /devices", body={"token": ""})[0], 400)
        self.assertEqual(self.call("POST /devices", body={"token": "abc"}), (200, {"registered": True}))

    def test_contacts(self):
        for bad in ({}, {"emails": "a@b.co"}, {"emails": ["nope"]}, {"emails": ["a@b.co"] * 4}):
            self.assertEqual(self.call("PUT /contacts", body=bad)[0], 400, bad)
        code, r = self.call("PUT /contacts", body={"emails": ["friend@example.com"]})
        self.assertEqual(code, 200, r)
        subs = boto3.client("sns").list_subscriptions()["Subscriptions"]
        self.assertEqual([s["Endpoint"] for s in subs], ["friend@example.com"])

    def test_gateway_routes_match_handler(self):
        stack = (Path(__file__).parent.parent / "infra/lib/crashgrid-stack.ts").read_text()
        declared = {f"{m} {p}" for m, p in re.findall(r"\[M\.(\w+), '([^']+)'\]", stack)}
        self.assertEqual(declared, set(api.ROUTES))
