"""Workflow step: tell the crashed driver's confirmed emergency contacts."""
import os
import time

from common import aws


def handler(event, _context=None):
    incident = aws.get_incident(event["incidentId"])
    if incident["status"] == "cancelled":
        aws.client("location").batch_delete_geofence(
            CollectionName=os.environ["GEOFENCES"], GeofenceIds=[f"inc-{event['incidentId']}"])
        return {**event, "notified": False}
    when = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(event["createdAt"]))
    aws.client("sns").publish(
        TopicArn=os.environ["CONTACT_TOPIC"], Subject="CrashGrid: possible accident",
        Message=f"{event['summary']}\nTime: {when}\n"
                f"Map: https://maps.google.com/?q={event['lat']},{event['lng']}\n"
                "If someone may be in danger, call local emergency services.",
        MessageAttributes={"userId": {"DataType": "String", "StringValue": event["userId"]}})
    return {**event, "notified": True}
