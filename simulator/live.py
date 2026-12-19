"""Drive the deployed API.  CG_API=... CG_TOKEN=<id token> python3 -m simulator.live crash|cancel|drive"""
import json
import os
import sys
import time
import urllib.request

from detection.gate import evaluate
from simulator.crash_replay import SCENARIOS

HERE = {"lat": 28.4595, "lng": 77.0266}


def call(method, path, body=None):
    req = urllib.request.Request(
        os.environ["CG_API"] + path, data=json.dumps(body or {}).encode(), method=method,
        headers={"authorization": os.environ["CG_TOKEN"], "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def main(action):
    journey = call("POST", "/journeys")["journeyId"]
    if action == "drive":  # approach the incident point from the south
        for step in range(10, -1, -1):
            r = call("POST", f"/journeys/{journey}/pings",
                     {"lat": HERE["lat"] - step * 0.002, "lng": HERE["lng"], "speed_kmph": 60})
            print(f"{step * 220} m away", r["alert"] or "")
            time.sleep(3)
    else:
        imu, fixes = SCENARIOS["collision"][0]
        features = evaluate(imu, fixes)["features"]
        r = call("POST", "/incidents", {"journeyId": journey, "features": features,
                                        "location": {**HERE, "accuracy_m": 8}})
        print("incident", r["incidentId"])
        if action == "cancel":
            call("POST", f"/incidents/{r['incidentId']}/cancel")
            print("cancelled")
    call("PUT", f"/journeys/{journey}/end")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("crash", "cancel", "drive"):
        sys.exit(__doc__)
    main(sys.argv[1])
