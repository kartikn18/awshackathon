"""Workflow step: advisory geofence around the incident."""
import os

from common import aws

RADIUS_M = 800


def handler(event, _context=None):
    aws.client("location").put_geofence(
        CollectionName=os.environ["GEOFENCES"], GeofenceId=f"inc-{event['incidentId']}",
        Geometry={"Circle": {"Center": [event["lng"], event["lat"]], "Radius": RADIUS_M}})
    return {"geofenceId": f"inc-{event['incidentId']}"}
