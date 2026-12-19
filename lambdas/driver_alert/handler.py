"""Location Service ENTER event -> alert that driver."""
import json
import time

from common import aws


def handler(event, _context=None):
    d = event["detail"]
    if d.get("EventType") != "ENTER":
        return {"skipped": "not an entry"}
    user, fence = d["DeviceId"], d["GeofenceId"]
    if fence.startswith("inc-"):
        incident = aws.get_incident(fence[4:])
        if not incident or incident["status"] in ("cancelled", "resolved"):
            return {"skipped": "incident closed"}
        if incident["userId"] == user:
            return {"skipped": "own incident"}
        message = incident.get("warning") or "Possible accident reported ahead. Slow down."
    else:
        rows = aws.all_items(aws.table("riskcells").query,
                             KeyConditionExpression="geohash6 = :g",
                             ExpressionAttributeValues={":g": fence[5:]})
        if not rows:
            return {"skipped": "no risk data"}
        message = max(rows, key=lambda r: r["updatedAt"])["message"]
    aws.table("users").update_item(
        Key={"userId": user}, UpdateExpression="SET lastAlert = :a",
        ExpressionAttributeValues={":a": {"message": message, "at": int(time.time()), "id": fence}})
    devices = aws.all_items(aws.table("devices").query, KeyConditionExpression="userId = :u",
                            ExpressionAttributeValues={":u": user})
    for device in devices:
        try:
            aws.client("sns").publish(
                TargetArn=device["endpointArn"], MessageStructure="json",
                Message=json.dumps({"default": message, "GCM": json.dumps(
                    {"notification": {"title": "CrashGrid", "body": message}})}))
        except Exception as e:
            print("push failed:", e)
    return {"alerted": user}
