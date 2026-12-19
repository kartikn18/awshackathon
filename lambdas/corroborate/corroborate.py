"""Raise confidence when independent users report the same area."""
from math import asin, cos, radians, sin, sqrt

RADIUS_M = 500
WINDOW_S = 300


def distance_m(a, b):
    lat1, lng1, lat2, lng2 = map(radians, (a["lat"], a["lng"], b["lat"], b["lng"]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6_371_000 * asin(sqrt(h))


def corroborate(report, others):
    """Reports are {userId, lat, lng, epoch}. One user counts once."""
    users = {o["userId"] for o in others
             if o["userId"] != report["userId"]
             and abs(o["epoch"] - report["epoch"]) <= WINDOW_S
             and distance_m(report, o) <= RADIUS_M}
    return {"independentReports": len(users),
            "tier": "confirmed" if users else "likely"}


def handler(event, _context=None):
    from common import aws, geo
    nearby = []
    for cell in geo.neighbourhood(event["lat"], event["lng"]):
        nearby += aws.all_items(
            aws.table("incidents").query, IndexName="byCell",
            KeyConditionExpression="geohash6 = :g AND createdAt >= :t",
            ExpressionAttributeValues={":g": cell, ":t": event["createdAt"] - WINDOW_S})
    as_report = lambda i: {"userId": i["userId"], "lat": i["lat"], "lng": i["lng"],
                           "epoch": i["createdAt"]}
    result = corroborate(as_report(event),
                         [as_report(i) for i in nearby if i["status"] != "cancelled"])
    probability = min(1.0, event["probability"] + 0.2 * result["independentReports"])
    # The driver not cancelling already makes it "likely"; weak scores stay "possible".
    tier = result["tier"] if result["independentReports"] or probability >= 0.6 else "possible"
    return {**event, "confidence": round(probability, 3), "tier": tier,
            "reports": result["independentReports"]}
