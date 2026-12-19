"""Feature order shared by training and inference."""
NAMES = ["peak_accel_g", "speed_before_kmph", "speed_after_kmph", "gyro_peak_dps", "stationary_s"]


def vector(features):
    return [float(features.get(n, 0)) for n in NAMES]
