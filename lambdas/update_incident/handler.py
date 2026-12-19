"""Workflow step: persist the outcome (status is left to the API and authorities)."""
from common import aws

FIELDS = ("probability", "scoredBy", "confidence", "tier", "reports", "summary", "warning", "notified")


def handler(event, _context=None):
    aws.set_fields(event["incidentId"], **{k: event[k] for k in FIELDS if k in event})
    return event
