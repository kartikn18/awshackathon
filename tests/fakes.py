"""In-memory stand-ins for DynamoDB and the AWS clients."""
import os
import sys
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambdas"))
from common import aws  # noqa: E402


class Table:
    def __init__(self, *keys):
        self.keys, self.items = keys, {}

    def _key(self, item):
        return tuple(item[k] for k in self.keys)

    def put_item(self, Item):
        self.items[self._key(Item)] = dict(Item)

    def get_item(self, Key):
        item = self.items.get(self._key(Key))
        return {"Item": item} if item else {}

    def scan(self):
        return {"Items": list(self.items.values())}

    def query(self, KeyConditionExpression, ExpressionAttributeValues, IndexName=None):
        field = KeyConditionExpression.split()[0]
        value = next(iter(ExpressionAttributeValues.values()))
        return {"Items": [i for i in self.items.values() if i[field] == value]}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues, ExpressionAttributeNames=None):
        item = self.items.setdefault(self._key(Key), dict(Key))
        for part in UpdateExpression[4:].split(", "):
            name, ref = part.split(" = ")
            item[(ExpressionAttributeNames or {}).get(name, name)] = ExpressionAttributeValues[ref]


def install():
    tables = {"users": Table("userId"), "devices": Table("userId", "deviceId"),
              "journeys": Table("userId", "journeyId"), "incidents": Table("incidentId"),
              "riskcells": Table("geohash6", "updatedAt"), "pings": Table("geohash6", "sampleId")}
    clients = {}

    def client(name):
        if name not in clients:
            clients[name] = MagicMock()
            clients[name].put_events.return_value = {"FailedEntryCount": 0}
            clients[name].generate_presigned_url.return_value = "https://upload.example"
        return clients[name]

    aws.table, aws.client = tables.__getitem__, client
    os.environ.update(TRACKER_NAME="t", EVENT_BUS="b", EVIDENCE_BUCKET="e",
                      CONTACT_TOPIC="arn:topic", GEOFENCES="g", WATCH_POINTS="[[28.4595, 77.0266]]")
    return tables, client
