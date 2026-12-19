"""Workflow step: alert text from Bedrock, with a template fallback."""
import json
import os
import re

from common import aws

BANNED = re.compile(r"injur|fatal|dead|death|died|kill|casualt", re.I)


def template(event):
    return {"warning": "Possible accident reported ahead. Slow down and keep your distance.",
            "summary": f"Possible accident reported ({event['tier']}, "
                       f"{event.get('reports', 0)} other report(s)) at "
                       f"{event['lat']:.5f}, {event['lng']:.5f}."}


def valid(text):
    return (isinstance(text, dict)
            and all(isinstance(text.get(k), str) and 0 < len(text[k]) <= limit
                    and not BANNED.search(text[k]) and "possible" in text[k].lower()
                    for k, limit in (("warning", 160), ("summary", 400))))


def handler(event, _context=None):
    text, model = template(event), os.environ.get("BEDROCK_MODEL_ID")
    if model:
        facts = {k: event.get(k) for k in ("tier", "reports", "lat", "lng", "features")}
        try:
            r = aws.client("bedrock-runtime").converse(
                modelId=model, inferenceConfig={"maxTokens": 300},
                system=[{"text": "Write road-safety alerts from the JSON facts. Reply with only "
                                 'JSON: {"warning": "<=160 chars for approaching drivers", '
                                 '"summary": "<=400 chars for responders"}. Both must say '
                                 "'possible accident'. Never mention injuries or deaths."}],
                messages=[{"role": "user", "content": [{"text": json.dumps(facts)}]}])
            out = r["output"]["message"]["content"][0]["text"]
            candidate = json.loads(out[out.index("{"):out.rindex("}") + 1])
            if valid(candidate):
                text = candidate
        except Exception as e:
            print("bedrock failed, using template:", e)
    return {"warning": text["warning"], "summary": text["summary"]}
