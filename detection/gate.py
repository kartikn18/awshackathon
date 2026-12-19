"""Stage 1 on-device crash gate. Reference implementation for the Android port."""
from dataclasses import dataclass
from math import sqrt


@dataclass(frozen=True)
class Imu:
    t: float
    ax: float  # g, including gravity
    ay: float
    az: float
    gx: float = 0.0  # deg/s
    gy: float = 0.0
    gz: float = 0.0


@dataclass(frozen=True)
class Fix:
    t: float
    speed_kmph: float
    accuracy_m: float = 8.0


@dataclass(frozen=True)
class Config:
    peak_accel_g: float = 4.0
    icy_peak_accel_g: float = 3.0      # used when the cell's risk score is high
    high_risk_score: int = 70
    speed_drop_kmph: float = 25
    speed_drop_window_s: float = 2
    stationary_kmph: float = 5
    post_impact_stationary_s: float = 10
    min_speed_before_kmph: float = 30
    gps_accuracy_max_m: float = 30
    free_fall_g: float = 0.3
    free_fall_min_s: float = 0.2


def magnitude(x, y, z):
    return sqrt(x * x + y * y + z * z)


def _free_fall_before(imu, t_impact, cfg):
    start = None
    for s in imu:
        if not t_impact - 2 <= s.t <= t_impact:
            continue
        if magnitude(s.ax, s.ay, s.az) < cfg.free_fall_g:
            start = s.t if start is None else start
            if s.t - start >= cfg.free_fall_min_s:
                return True
        else:
            start = None
    return False


def evaluate(imu, fixes, risk_score=0, cfg=Config()):
    """Return {candidate, reason, confidence, features} for one buffered window."""
    def result(candidate, reason, confidence="none", **features):
        return {"candidate": candidate, "reason": reason,
                "confidence": confidence, "features": features}

    if not imu:
        return result(False, "no_sensor_data")
    peak = max(imu, key=lambda s: magnitude(s.ax, s.ay, s.az))
    peak_g = magnitude(peak.ax, peak.ay, peak.az)
    threshold = cfg.icy_peak_accel_g if risk_score >= cfg.high_risk_score else cfg.peak_accel_g
    if peak_g < threshold:
        return result(False, "no_impact")

    t = peak.t
    free_fall = _free_fall_before(imu, t, cfg)
    features = {
        "peak_accel_g": round(peak_g, 2),
        "gyro_peak_dps": round(max(magnitude(s.gx, s.gy, s.gz) for s in imu)),
        "free_fall_detected": free_fall,
    }

    good = sorted((f for f in fixes if f.accuracy_m <= cfg.gps_accuracy_max_m), key=lambda f: f.t)
    before = [f for f in good if t - 10 <= f.t <= t]
    after = [f for f in good if f.t >= t + cfg.speed_drop_window_s]
    if not before or not after:
        # Poor GPS: do not discard, but a free fall alone looks like a dropped phone.
        if free_fall:
            return result(False, "phone_drop", **features)
        return result(True, "impact_without_gps", "low", **features)

    speed_before = before[-1].speed_kmph
    speed_after = after[0].speed_kmph
    features.update(speed_before_kmph=speed_before, speed_after_kmph=speed_after)
    if speed_before < cfg.min_speed_before_kmph:
        return result(False, "not_in_motion", **features)
    # A phone can fly off its mount in a real crash, so free fall is rejected
    # only when the vehicle did not also decelerate.
    if speed_before - speed_after < cfg.speed_drop_kmph:
        return result(False, "phone_drop" if free_fall else "no_speed_drop", **features)

    stopped_until = t + cfg.speed_drop_window_s
    for f in after:
        if f.speed_kmph > cfg.stationary_kmph:
            return result(False, "kept_moving", **features)
        stopped_until = f.t
    features["stationary_s"] = round(stopped_until - t)
    if stopped_until - t < cfg.post_impact_stationary_s:
        return result(False, "waiting_for_stationary", **features)
    return result(True, "impact_speed_drop_stationary", "normal", **features)
