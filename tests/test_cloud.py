import json
import unittest
from unittest.mock import patch

from tests import fakes
from api import handler as api
from bedrock_summary import handler as summary
from classify import handler as classify
from common import geo
from corroborate import corroborate
from driver_alert import handler as driver_alert
from geofence import handler as geofence
from notify import handler as notify
from update_incident import handler as update
from weather_risk import handler as weather

FEATURES = {"peak_accel_g": 5.8, "speed_before_kmph": 82, "speed_after_kmph": 3,
            "gyro_peak_dps": 410, "stationary_s": 14, "free_fall_detected": False}


class Cloud(unittest.TestCase):
    def setUp(self):
        self.tables, self.client = fakes.install()

    def call(self, route, user="a", body=None, item_id=None, groups=""):
        r = api.handler({"routeKey": route, "body": json.dumps(body or {}),
                         "pathParameters": {"id": item_id},
                         "requestContext": {"authorizer": {"jwt": {"claims": {
                             "sub": user, "cognito:groups": groups}}}}})
        return r["statusCode"], json.loads(r["body"])

    def report(self, user):
        _, j = self.call("POST /journeys", user)
        code, r = self.call("POST /incidents", user, {
            "journeyId": j["journeyId"], "features": FEATURES,
            "location": {"lat": 28.4595, "lng": 77.0266, "accuracy_m": 8}})
        self.assertEqual(code, 200, r)
        sent = self.client("events").put_events.call_args.kwargs["Entries"][0]
        return json.loads(sent["Detail"])

    def run_workflow(self, event):
        state = corroborate.handler(classify.handler(event))
        state.update(summary.handler(state))
        geofence.handler(state)
        return update.handler(notify.handler(state))

    def test_crash_to_contacts_to_approaching_driver(self):
        self.report("b")
        state = self.run_workflow(self.report("a"))
        self.assertEqual((state["tier"], state["reports"]), ("confirmed", 1))
        self.client("sns").publish.assert_called_once()
        enter = lambda user: driver_alert.handler({"detail": {
            "EventType": "ENTER", "DeviceId": user, "GeofenceId": "inc-" + state["incidentId"]}})
        self.assertEqual(enter("a"), {"skipped": "own incident"})
        self.assertEqual(enter("c"), {"alerted": "c"})
        _, j = self.call("POST /journeys", "c")
        _, pinged = self.call("POST /journeys/{id}/pings", "c",
                              {"lat": 28.46, "lng": 77.02, "speed_kmph": 60}, j["journeyId"])
        self.assertIn("Possible accident", pinged["alert"]["message"])

    def test_cancelled_incident_notifies_nobody(self):
        event = self.report("a")
        self.call("POST /incidents/{id}/cancel", "a", item_id=event["incidentId"])
        self.assertFalse(self.run_workflow(event)["notified"])
        self.client("sns").publish.assert_not_called()

    def test_permissions_and_validation(self):
        event = self.report("a")
        self.assertEqual(self.call("GET /incidents", "a")[0], 403)
        self.assertEqual(self.call("GET /incidents", "p", groups="[authority]")[0], 200)
        self.assertEqual(self.call("POST /incidents/{id}/cancel", "z", item_id=event["incidentId"])[0], 404)
        self.assertEqual(self.call("POST /incidents", "a", {"location": {"lat": 999}})[0], 400)

    def test_summary_rejects_unsafe_model_text(self):
        bad = {"warning": "Possible accident, two injured", "summary": "possible accident"}
        self.assertFalse(summary.valid(bad))

    def test_fog_creates_geofence_and_alerts(self):
        clear = {"visibility_m": 9000, "temp_c": 9, "dew_point_c": 8, "precip_mm_h": 0, "gust_kmph": 5}
        with patch.object(weather, "weather", return_value=clear):
            out = weather.handler({"override": {"visibility_m": 40}})
        self.assertEqual(out["cells"][0]["level"], "high")
        self.client("location").put_geofence.assert_called_once()
        fence = "risk-" + geo.encode(28.4595, 77.0266)
        driver_alert.handler({"detail": {"EventType": "ENTER", "DeviceId": "c", "GeofenceId": fence}})
        self.assertIn("fog", self.tables["users"].items[("c",)]["lastAlert"]["message"])


class Geo(unittest.TestCase):
    def test_geohash(self):
        self.assertEqual(geo.encode(57.64911, 10.40744), "u4pruy")
