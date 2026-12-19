"""Lazy AWS access, so pure logic imports and tests run without boto3."""
import json
import os
from decimal import Decimal
from functools import lru_cache


@lru_cache
def client(name):
    import boto3
    if name == "s3":  # presigned uploads need SigV4 on the regional endpoint
        from botocore.config import Config
        region = os.environ["AWS_REGION"]
        return boto3.client(name, endpoint_url=f"https://s3.{region}.amazonaws.com",
                            config=Config(signature_version="s3v4"))
    return boto3.client(name)


@lru_cache
def table(name):
    """name is the logical table name; the real one comes from TABLE_<NAME>."""
    import boto3
    return boto3.resource("dynamodb").Table(os.environ[f"TABLE_{name.upper()}"])


def to_ddb(obj):
    return json.loads(json.dumps(obj), parse_float=Decimal)


def from_ddb(obj):
    return json.loads(json.dumps(obj, default=lambda d: int(d) if d == int(d) else float(d)))


def all_items(method, **kwargs):
    """Follow DynamoDB pagination for query or scan."""
    items = []
    while True:
        page = method(**kwargs)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return from_ddb(items)
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def get_incident(incident_id):
    item = table("incidents").get_item(Key={"incidentId": incident_id}).get("Item")
    return from_ddb(item) if item else None


def set_fields(incident_id, **fields):
    names = {f"#{k}": k for k in fields}
    values = {f":{k}": v for k, v in fields.items()}
    table("incidents").update_item(
        Key={"incidentId": incident_id},
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=to_ddb(values))
