"""Workflow step 1: crash probability from SageMaker, or the rule score."""
import json
import os

from common import aws
from common.features import vector


def rule_score(f):
    drop = max(0, f.get("speed_before_kmph", 0) - f.get("speed_after_kmph", 0))
    value = (0.4 * min(f["peak_accel_g"] / 6, 1) + 0.4 * min(drop / 50, 1)
             + 0.2 * min(f.get("stationary_s", 0) / 10, 1))
    # No GPS evidence: stay above the alert threshold, but not by much.
    if "speed_before_kmph" not in f:
        value = max(value, 0.4)
    return round(value, 3)


def handler(event, _context=None):
    f = event["features"]
    probability, source = rule_score(f), "rules"
    endpoint = os.environ.get("SAGEMAKER_ENDPOINT")
    if endpoint and "speed_before_kmph" in f:
        try:
            r = aws.client("sagemaker-runtime").invoke_endpoint(
                EndpointName=endpoint, ContentType="application/json",
                Body=json.dumps({"instances": [vector(f)]}))
            probability, source = float(json.loads(r["Body"].read())[0]), "model"
        except Exception as e:  # never block an alert on the model
            print("classifier unavailable:", e)
    return {**event, "probability": probability, "scoredBy": source}
