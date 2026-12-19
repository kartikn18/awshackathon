import unittest

from detection.gate import evaluate
from lambdas.corroborate.corroborate import corroborate
from lambdas.weather_risk.risk import factors, score
from simulator.crash_replay import SCENARIOS, window

FOG = dict(visibility_m=30, temp_c=9, dew_point_c=8.5, precip_mm_h=0, gust_kmph=5)


class Gate(unittest.TestCase):
    def test_scenarios(self):
        for name, ((imu, fixes), expected) in SCENARIOS.items():
            with self.subTest(name):
                self.assertEqual(evaluate(imu, fixes)["candidate"], expected)

    def test_high_risk_lowers_threshold(self):
        imu, fixes = window(spike_g=3.5, after=0)
        self.assertFalse(evaluate(imu, fixes)["candidate"])
        self.assertTrue(evaluate(imu, fixes, risk_score=75)["candidate"])


class Risk(unittest.TestCase):
    def test_dense_fog_with_and_without_floor(self):
        self.assertEqual(score(factors(**FOG), floors={})["level"], "low")
        self.assertEqual(score(factors(**FOG))["level"], "high")

    def test_clear_day(self):
        self.assertEqual(score(factors(10000, 20, 8, 0, 10))["score"], 0)


class Corroboration(unittest.TestCase):
    def test_only_other_nearby_recent_users_count(self):
        me = dict(userId="a", lat=28.4595, lng=77.0266, epoch=1000)
        self.assertEqual(corroborate(me, [me])["tier"], "likely")
        self.assertEqual(corroborate(me, [{**me, "userId": "b", "lat": 28.47}])["tier"], "likely")
        self.assertEqual(corroborate(me, [{**me, "userId": "b", "epoch": 1400}])["tier"], "likely")
        self.assertEqual(corroborate(me, [{**me, "userId": "b"}])["tier"], "confirmed")


if __name__ == "__main__":
    unittest.main()
