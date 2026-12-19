"""Every 10 minutes: score watched cells and keep advisory geofences in step.

Test with {"override": {"visibility_m": 40}} to simulate fog.
"""
import json
import os
import time
import urllib.request

from common import aws, geo
from weather_risk.risk import factors, score

URL = ("https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}&current="
       "temperature_2m,dew_point_2m,precipitation,wind_gusts_10m,visibility")


def weather(lat, lng):
    with urllib.request.urlopen(URL.format(lat, lng), timeout=10) as r:
        c = json.load(r)["current"]
    return {"visibility_m": c["visibility"], "temp_c": c["temperature_2m"],
            "dew_point_c": c["dew_point_2m"], "gust_kmph": c["wind_gusts_10m"],
            # precipitation is the total over the interval, not an hourly rate
            "precip_mm_h": c["precipitation"] * 3600 / c["interval"]}


def speeds(cell, now):
    rows = aws.all_items(aws.table("pings").query, KeyConditionExpression="geohash6 = :g",
                         ExpressionAttributeValues={":g": cell})
    recent = [r["speed"] for r in rows if int(r["sampleId"].split("#")[0]) >= now - 600]
    if len(recent) < 5 or len(rows) < 20:
        return {}
    return {"avg_speed": sum(recent) / len(recent),
            "usual_speed": sum(r["speed"] for r in rows) / len(rows)}


def incident_count(cell, now):
    rows = aws.all_items(aws.table("incidents").query, IndexName="byCell",
                         KeyConditionExpression="geohash6 = :g AND createdAt >= :t",
                         ExpressionAttributeValues={":g": cell, ":t": now - 7 * 86400})
    return sum(r["status"] != "cancelled" for r in rows)


def message(f):
    worst = max(("fog", "ice", "rain", "wind"), key=lambda k: f[k])
    return {"fog": "Dense fog ahead, reduce speed.", "ice": "Possible ice ahead, reduce speed.",
            "rain": "Heavy rain ahead, reduce speed.", "wind": "Strong winds ahead, take care."}[worst] \
        if f[worst] > 0 else "Hazardous stretch ahead, take care."


def handler(event, _context=None):
    now, results = int(time.time()), []
    for lat, lng in json.loads(os.environ["WATCH_POINTS"]):
        cell = geo.encode(lat, lng)
        try:
            override = event.get("override", {})
            obs = {**weather(lat, lng), **override}
            r = score(factors(**obs, **speeds(cell, now), recent_incidents=incident_count(cell, now)))
        except Exception as e:  # one bad point must not stop the others
            print(f"cell {cell} failed:", e)
            continue
        row = {"geohash6": cell, "updatedAt": now, "lat": lat, "lng": lng,
               "message": message(r["factors"]), "ttl": now + 86400, **r}
        aws.table("riskcells").put_item(Item=aws.to_ddb(row))
        location, fence = aws.client("location"), f"risk-{cell}"
        if r["score"] >= 40:
            location.put_geofence(CollectionName=os.environ["GEOFENCES"], GeofenceId=fence,
                                  Geometry={"Circle": {"Center": [lng, lat], "Radius": 1000}})
        else:
            location.batch_delete_geofence(CollectionName=os.environ["GEOFENCES"], GeofenceIds=[fence])
        results.append({"cell": cell, "score": r["score"], "level": r["level"]})
    return {"cells": results}
