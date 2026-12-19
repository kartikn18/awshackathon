"""Replay crash and non-crash windows through the gate.  python3 -m simulator.crash_replay"""
from detection.gate import Fix, Imu, evaluate

IMPACT = 10.0


def window(spike_g=1.0, before=80, after=80, free_fall=False, accuracy=8):
    imu = []
    for i in range(30 * 50):
        t = i / 50
        g = 1.0
        if free_fall and IMPACT - 0.4 <= t < IMPACT:
            g = 0.05
        if IMPACT <= t < IMPACT + 0.1:
            g = spike_g
        imu.append(Imu(t, 0.0, 0.0, g))
    fixes = [Fix(t, before if t <= IMPACT else after, accuracy) for t in range(30)]
    return imu, fixes


SCENARIOS = {
    "normal_driving": (window(), False),
    "hard_braking": (window(spike_g=1.3, after=20), False),
    "phone_dropped": (window(spike_g=6, free_fall=True), False),
    "pothole": (window(spike_g=4.5), False),
    "collision": (window(spike_g=5.8, after=0), True),
    "collision_phone_flies_off_mount": (window(spike_g=5.8, after=0, free_fall=True), True),
    "collision_poor_gps": (window(spike_g=5.8, after=0, accuracy=80), True),
}

if __name__ == "__main__":
    for name, ((imu, fixes), expected) in SCENARIOS.items():
        r = evaluate(imu, fixes)
        mark = "PASS" if r["candidate"] == expected else "FAIL"
        print(f"{mark}  {name:34} candidate={r['candidate']!s:5}  {r['reason']}")
