package com.crashgrid

import kotlin.math.roundToInt
import kotlin.math.sqrt

// Port of detection/gate.py. Keep the two in step.
data class Imu(val t: Double, val ax: Double, val ay: Double, val az: Double,
               val gx: Double = 0.0, val gy: Double = 0.0, val gz: Double = 0.0) {
    val accel get() = sqrt(ax * ax + ay * ay + az * az)
    val gyro get() = sqrt(gx * gx + gy * gy + gz * gz)
}

data class Fix(val t: Double, val speedKmph: Double, val accuracyM: Double,
               val lat: Double, val lng: Double)

data class Verdict(val candidate: Boolean, val reason: String,
                   val features: Map<String, Any> = emptyMap())

object CrashGate {
    const val PEAK_G = 4.0

    fun evaluate(imu: List<Imu>, fixes: List<Fix>): Verdict {
        val peak = imu.maxByOrNull { it.accel } ?: return Verdict(false, "no_sensor_data")
        if (peak.accel < PEAK_G) return Verdict(false, "no_impact")
        val t = peak.t
        val freeFall = freeFallBefore(imu, t)
        val features = mutableMapOf<String, Any>(
            "peak_accel_g" to peak.accel,
            "gyro_peak_dps" to imu.maxOf { it.gyro }.roundToInt(),
            "free_fall_detected" to freeFall)

        val good = fixes.filter { it.accuracyM <= 30 }.sortedBy { it.t }
        val before = good.filter { it.t >= t - 10 && it.t <= t }
        val after = good.filter { it.t >= t + 2 }
        if (before.isEmpty() || after.isEmpty()) {
            return if (freeFall) Verdict(false, "phone_drop", features)
            else Verdict(true, "impact_without_gps", features)
        }
        val speedBefore = before.last().speedKmph
        val speedAfter = after.first().speedKmph
        features["speed_before_kmph"] = speedBefore
        features["speed_after_kmph"] = speedAfter
        if (speedBefore < 30) return Verdict(false, "not_in_motion", features)
        if (speedBefore - speedAfter < 25)
            return Verdict(false, if (freeFall) "phone_drop" else "no_speed_drop", features)

        var stoppedUntil = t + 2
        for (f in after) {
            if (f.speedKmph > 5) return Verdict(false, "kept_moving", features)
            stoppedUntil = f.t
        }
        features["stationary_s"] = (stoppedUntil - t).roundToInt()
        return if (stoppedUntil - t < 10) Verdict(false, "waiting_for_stationary", features)
        else Verdict(true, "impact_speed_drop_stationary", features)
    }

    private fun freeFallBefore(imu: List<Imu>, impact: Double): Boolean {
        var start: Double? = null
        for (s in imu) {
            if (s.t < impact - 2 || s.t > impact) continue
            if (s.accel < 0.3) {
                val from = start ?: s.t
                start = from
                if (s.t - from >= 0.2) return true
            } else start = null
        }
        return false
    }
}
