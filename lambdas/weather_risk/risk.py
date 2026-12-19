"""Road-cell risk score (v1 weights from the README)."""

WEIGHTS = {"fog": 0.35, "ice": 0.20, "rain": 0.10, "wind": 0.05,
           "speed_anomaly": 0.15, "recent_incident": 0.15}

# Minimum score when a single hazard is severe. Without this, the densest fog
# scores only 35 (Low) and never alerts anyone. Pass floors={} to disable.
FLOORS = {"fog": (0.8, 70), "ice": (0.8, 70)}


def clamp(x):
    return max(0.0, min(1.0, x))


def factors(visibility_m, temp_c, dew_point_c, precip_mm_h, gust_kmph,
            avg_speed=None, usual_speed=None, recent_incidents=0):
    moist = precip_mm_h > 0 or temp_c - dew_point_c <= 2
    anomaly = 0.0
    if avg_speed is not None and usual_speed:
        anomaly = clamp((usual_speed - avg_speed) / usual_speed / 0.5)  # 50% slowdown = 1
    return {
        "fog": clamp((1000 - visibility_m) / 950),     # 1 at 50 m, 0 at 1 km
        "ice": clamp((4 - temp_c) / 4) if moist else 0.0,
        "rain": clamp(precip_mm_h / 7.5),
        "wind": clamp((gust_kmph - 30) / 50),
        "speed_anomaly": anomaly,
        "recent_incident": clamp(recent_incidents / 3),
    }


def level(score):
    if score >= 85:
        return "critical"
    if score >= 70:
        return "high"
    if score >= 40:
        return "elevated"
    return "low"


def score(f, floors=FLOORS):
    value = 100 * sum(WEIGHTS[k] * f[k] for k in WEIGHTS)
    for name, (at, minimum) in floors.items():
        if f[name] >= at:
            value = max(value, minimum)
    value = round(value)
    return {"score": value, "level": level(value), "factors": f}
