"""All HTTP API routes (Cognito JWT is verified by API Gateway)."""
import base64
import json
import os
import time
import uuid

from common import aws, geo

STATUSES = ["reported", "acknowledged", "dispatched", "resolved"]
RETENTION_S = 30 * 86400


class Error(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def number(obj, key, low, high):
    v = obj.get(key) if isinstance(obj, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise Error(400, f"{key} must be a number from {low} to {high}")
    return v


def require_authority(claims):
    if "authority" not in str(claims.get("cognito:groups", "")).strip("[]").replace(",", " ").split():
        raise Error(403, "authority group required")


def own_journey(user, journey_id):
    if not journey_id:
        raise Error(400, "journeyId required")
    item = aws.table("journeys").get_item(Key={"userId": user, "journeyId": journey_id}).get("Item")
    if not item:
        raise Error(404, "journey not found")
    return item


def start_journey(user, **_):
    journey_id = "j_" + uuid.uuid4().hex[:10]
    now = int(time.time())
    aws.table("journeys").put_item(Item={"userId": user, "journeyId": journey_id,
                                         "startedAt": now, "active": True, "ttl": now + RETENTION_S})
    return {"journeyId": journey_id}


def ping(user, journey_id, body, **_):
    if not own_journey(user, journey_id)["active"]:
        raise Error(409, "journey has ended")
    lat, lng = number(body, "lat", -90, 90), number(body, "lng", -180, 180)
    speed = number(body, "speed_kmph", 0, 400)
    now = int(time.time())
    aws.client("location").batch_update_device_position(
        TrackerName=os.environ["TRACKER_NAME"],
        Updates=[{"DeviceId": user, "Position": [lng, lat],
                  "SampleTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}])
    # Crowd speed sample: deliberately carries no user id.
    aws.table("pings").put_item(Item=aws.to_ddb({
        "geohash6": geo.encode(lat, lng), "sampleId": f"{now}#{uuid.uuid4().hex[:8]}",
        "speed": speed, "ttl": now + 86400}))
    item = aws.table("users").get_item(Key={"userId": user}).get("Item") or {}
    alert = aws.from_ddb(item.get("lastAlert"))
    return {"alert": alert if alert and now - alert["at"] < 120 else None}


def end_journey(user, journey_id, **_):
    own_journey(user, journey_id)
    aws.table("journeys").update_item(
        Key={"userId": user, "journeyId": journey_id},
        UpdateExpression="SET #active = :a",  # ACTIVE is a DynamoDB reserved word
        ExpressionAttributeNames={"#active": "active"}, ExpressionAttributeValues={":a": False})
    return {"ended": journey_id}


def create_incident(user, body, **_):
    loc, features = body.get("location"), body.get("features")
    lat, lng = number(loc, "lat", -90, 90), number(loc, "lng", -180, 180)
    accuracy = number(loc, "accuracy_m", 0, 100000)
    clean = {"peak_accel_g": number(features, "peak_accel_g", 0, 100),
             "free_fall_detected": bool(features.get("free_fall_detected"))}
    for key, high in (("speed_before_kmph", 400), ("speed_after_kmph", 400),
                      ("gyro_peak_dps", 10000), ("stationary_s", 3600)):
        if features.get(key) is not None:
            clean[key] = number(features, key, 0, high)
    journey_id = str(body.get("journeyId", ""))
    own_journey(user, journey_id)
    incident_id = "i_" + uuid.uuid4().hex[:12]
    key = f"evidence/{incident_id}.json.gz"
    now = int(time.time())
    incident = {"incidentId": incident_id, "userId": user, "journeyId": journey_id,
                "lat": lat, "lng": lng, "accuracy_m": accuracy, "geohash6": geo.encode(lat, lng),
                "createdAt": now, "status": "reported", "features": clean, "evidenceKey": key}
    aws.table("incidents").put_item(Item=aws.to_ddb(incident))
    sent = aws.client("events").put_events(Entries=[{
        "EventBusName": os.environ["EVENT_BUS"], "Source": "crashgrid.api",
        "DetailType": "IncidentCreated", "Detail": json.dumps(incident)}])
    if sent.get("FailedEntryCount"):
        raise Error(503, "could not start incident workflow, retry")
    upload = aws.client("s3").generate_presigned_url(
        "put_object", Params={"Bucket": os.environ["EVIDENCE_BUCKET"], "Key": key}, ExpiresIn=600)
    return {"incidentId": incident_id, "evidenceUploadUrl": upload}


def cancel_incident(user, incident_id, **_):
    incident = aws.get_incident(incident_id)
    if not incident or incident["userId"] != user:
        raise Error(404, "incident not found")
    aws.set_fields(incident_id, status="cancelled")
    delete_geofence(incident_id)
    return {"status": "cancelled"}


def delete_geofence(incident_id):
    aws.client("location").batch_delete_geofence(
        CollectionName=os.environ["GEOFENCES"], GeofenceIds=[f"inc-{incident_id}"])


def in_bbox(items, query):
    if not query.get("bbox"):
        return items
    try:
        west, south, east, north = map(float, query["bbox"].split(","))
    except ValueError:
        raise Error(400, "bbox must be west,south,east,north")
    return [i for i in items if south <= i["lat"] <= north and west <= i["lng"] <= east]


def list_incidents(claims, query, **_):
    require_authority(claims)
    items = aws.all_items(aws.table("incidents").scan)
    if query.get("status"):
        items = [i for i in items if i["status"] == query["status"]]
    items = in_bbox(items, query)
    return {"incidents": sorted(items, key=lambda i: -i["createdAt"])[:200]}


def set_status(claims, incident_id, body, **_):
    require_authority(claims)
    if body.get("status") not in STATUSES:
        raise Error(400, f"status must be one of {STATUSES}")
    incident = aws.get_incident(incident_id)
    if not incident:
        raise Error(404, "incident not found")
    if incident["status"] == "cancelled":
        raise Error(409, "the driver cancelled this incident")
    aws.set_fields(incident_id, status=body["status"])
    if body["status"] == "resolved":
        delete_geofence(incident_id)
    return {"status": body["status"]}


def risk_cells(query, **_):
    latest = {}
    for row in aws.all_items(aws.table("riskcells").scan):
        if row["updatedAt"] > latest.get(row["geohash6"], {}).get("updatedAt", 0):
            latest[row["geohash6"]] = row
    return {"cells": in_bbox(list(latest.values()), query)}


def hotspots(claims, **_):
    require_authority(claims)
    cells = {}
    for i in aws.all_items(aws.table("incidents").scan):
        if i["status"] != "cancelled":
            c = cells.setdefault(i["geohash6"], {"geohash6": i["geohash6"], "count": 0,
                                                  "lat": i["lat"], "lng": i["lng"]})
            c["count"] += 1
    return {"hotspots": sorted(cells.values(), key=lambda c: -c["count"])[:20]}


def register_device(user, body, **_):
    app = os.environ.get("PLATFORM_APP_ARN")
    token = str(body.get("token", ""))
    if not app:
        raise Error(501, "mobile push is not configured")
    if not 0 < len(token) <= 4096:
        raise Error(400, "token required")
    arn = aws.client("sns").create_platform_endpoint(
        PlatformApplicationArn=app, Token=token)["EndpointArn"]
    aws.table("devices").put_item(Item={"userId": user, "deviceId": arn[-36:], "endpointArn": arn})
    return {"registered": True}


def put_contacts(user, body, **_):
    emails = body.get("emails")
    if (not isinstance(emails, list) or len(emails) > 3
            or not all(isinstance(e, str) and "@" in e and len(e) <= 254 for e in emails)):
        raise Error(400, "emails must be a list of up to 3 addresses")
    sns = aws.client("sns")
    for email in emails:
        # SNS emails a confirmation link; nothing is delivered until they accept.
        try:
            sns.subscribe(TopicArn=os.environ["CONTACT_TOPIC"], Protocol="email", Endpoint=email,
                          Attributes={"FilterPolicy": json.dumps({"userId": [user]})})
        except sns.exceptions.InvalidParameterException:
            raise Error(409, f"{email} is already a contact for another user")
    return {"pendingConfirmation": emails}


ROUTES = {
    "POST /journeys": start_journey,
    "POST /journeys/{id}/pings": ping,
    "PUT /journeys/{id}/end": end_journey,
    "POST /incidents": create_incident,
    "POST /incidents/{id}/cancel": cancel_incident,
    "GET /incidents": list_incidents,
    "PATCH /incidents/{id}/status": set_status,
    "GET /risk-cells": risk_cells,
    "GET /analytics/hotspots": hotspots,
    "POST /devices": register_device,
    "PUT /contacts": put_contacts,
}


def handler(event, _context=None):
    code = 200
    try:
        route = ROUTES[event["routeKey"]]
        claims = event["requestContext"]["authorizer"]["jwt"]["claims"]
        raw = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw)
        try:
            body = json.loads(raw)
        except ValueError:
            raise Error(400, "body must be JSON")
        if not isinstance(body, dict):
            raise Error(400, "body must be a JSON object")
        item_id = (event.get("pathParameters") or {}).get("id")
        result = route(user=claims["sub"], claims=claims, body=body,
                       journey_id=item_id, incident_id=item_id,
                       query=event.get("queryStringParameters") or {})
    except Error as e:
        code, result = e.code, {"error": str(e)}
    return {"statusCode": code, "headers": {"content-type": "application/json"},
            "body": json.dumps(result)}
