package com.crashgrid

import android.annotation.SuppressLint
import android.app.*
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.*
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.media.RingtoneManager
import android.os.*
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors
import java.util.zip.GZIPOutputStream

class DriveService : Service(), SensorEventListener, LocationListener {
    private val thread = HandlerThread("drive").apply { start() }
    private val handler by lazy { Handler(thread.looper) }  // sensors, GPS and state
    private val network = Executors.newSingleThreadExecutor()
    private val api by lazy { Api(this) }
    private val imu = ArrayDeque<Imu>()
    private val fixes = ArrayDeque<Fix>()
    private var gyro = DoubleArray(3)
    private var checking = false
    private var countdown: Runnable? = null
    private var alarm: android.media.Ringtone? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var lastPing = 0.0
    private var lastAlert = ""
    private var started = false
    @Volatile private var journey: String? = null

    override fun onBind(intent: Intent?) = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_OK) handler.post { cancelCountdown() }
        else if (!started) begin()
        if (!started) stopSelf()
        return START_NOT_STICKY
    }

    @SuppressLint("MissingPermission", "WakelockTimeout")  // MainActivity checks permission
    private fun begin() {
        started = true
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("drive", "Journey", NotificationManager.IMPORTANCE_LOW))
        manager.createNotificationChannel(NotificationChannel("alert", "Alerts", NotificationManager.IMPORTANCE_HIGH))
        val note = Notification.Builder(this, "drive").setContentTitle("CrashGrid is monitoring")
            .setSmallIcon(android.R.drawable.ic_menu_compass).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION)
        else startForeground(1, note)
        wakeLock = getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "crashgrid:drive").apply { acquire() }
        val sensors = getSystemService(SensorManager::class.java)
        for (type in listOf(Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_GYROSCOPE)) {
            sensors.getDefaultSensor(type)?.let { sensors.registerListener(this, it, 20_000, handler) }
        }
        getSystemService(LocationManager::class.java)
            .requestLocationUpdates(LocationManager.GPS_PROVIDER, 1000L, 0f, this, thread.looper)
        network.execute {
            runCatching { journey = api.call("POST", "/journeys").getString("journeyId") }
        }
    }

    override fun onSensorChanged(e: SensorEvent) {
        if (e.sensor.type == Sensor.TYPE_GYROSCOPE) {
            gyro = DoubleArray(3) { Math.toDegrees(e.values[it].toDouble()) }
            return
        }
        val g = SensorManager.GRAVITY_EARTH.toDouble()
        val s = Imu(e.timestamp / 1e9, e.values[0] / g, e.values[1] / g, e.values[2] / g, gyro[0], gyro[1], gyro[2])
        imu.addLast(s)
        while (s.t - imu.first().t > 30) imu.removeFirst()
        if (!checking && countdown == null && s.accel >= CrashGate.PEAK_G) {
            checking = true
            handler.postDelayed({ check(0) }, 13_000)
        }
    }

    private fun check(attempt: Int) {
        val verdict = CrashGate.evaluate(imu.toList(), fixes.toList())
        if (verdict.reason == "waiting_for_stationary" && attempt < 3) {
            handler.postDelayed({ check(attempt + 1) }, 2_000)
            return
        }
        checking = false
        if (verdict.candidate) startCountdown(verdict) else imu.clear()
    }

    private fun startCountdown(verdict: Verdict) {
        val fix = fixes.lastOrNull() ?: return
        val window = imu.toList()
        val task = Runnable {
            stopAlarm()
            countdown = null
            imu.clear()
            submit(verdict, fix, window)
        }
        countdown = task
        handler.postDelayed(task, 30_000)
        alarm = RingtoneManager.getRingtone(this, RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM))
            ?.apply { play() }
        getSystemService(Vibrator::class.java)
            .vibrate(VibrationEffect.createWaveform(longArrayOf(0, 800, 400), 0))
        val ok = PendingIntent.getService(this, 0, Intent(this, DriveService::class.java).setAction(ACTION_OK),
            PendingIntent.FLAG_IMMUTABLE)
        notify(2, "Crash detected? Alerting in 30 s", "Tap I'm OK to cancel",
            Notification.Action.Builder(null, "I'M OK", ok).build())
    }

    private fun cancelCountdown() {
        countdown?.let { handler.removeCallbacks(it) } ?: return
        countdown = null
        imu.clear()
        stopAlarm()
    }

    private fun stopAlarm() {
        alarm?.stop()
        getSystemService(Vibrator::class.java).cancel()
        getSystemService(NotificationManager::class.java).cancel(2)
    }

    private fun submit(verdict: Verdict, fix: Fix, window: List<Imu>) = network.execute {
        for (attempt in 1..6) {
            val result = runCatching {
                if (journey == null) journey = api.call("POST", "/journeys").getString("journeyId")
                api.call("POST", "/incidents", JSONObject()
                    .put("journeyId", journey)
                    .put("location", JSONObject().put("lat", fix.lat).put("lng", fix.lng)
                        .put("accuracy_m", fix.accuracyM))
                    .put("features", JSONObject(verdict.features)))
            }.getOrNull()
            if (result != null) {
                notify(3, "Possible accident reported", "Your contacts are being told.")
                runCatching { api.upload(result.getString("evidenceUploadUrl"), gzip(window)) }
                return@execute
            }
            Thread.sleep(5_000L * attempt)
        }
        notify(3, "Report NOT sent", "No connection. Call emergency services yourself.")
    }

    private fun gzip(window: List<Imu>): ByteArray {
        val rows = JSONArray()
        window.forEach { rows.put(JSONArray(listOf(it.t, it.ax, it.ay, it.az, it.gx, it.gy, it.gz))) }
        val out = ByteArrayOutputStream()
        GZIPOutputStream(out).use { it.write(rows.toString().toByteArray()) }
        return out.toByteArray()
    }

    override fun onLocationChanged(l: Location) {
        val fix = Fix(l.elapsedRealtimeNanos / 1e9, l.speed * 3.6, l.accuracy.toDouble(), l.latitude, l.longitude)
        fixes.addLast(fix)
        while (fix.t - fixes.first().t > 30) fixes.removeFirst()
        if (fix.t - lastPing < 5) return
        lastPing = fix.t
        network.execute {
            val id = journey ?: return@execute
            runCatching {
                val alert = api.call("POST", "/journeys/$id/pings", JSONObject()
                    .put("lat", fix.lat).put("lng", fix.lng).put("speed_kmph", fix.speedKmph))
                    .optJSONObject("alert") ?: return@execute
                val key = alert.getString("id") + alert.getLong("at")
                if (key != lastAlert) {
                    lastAlert = key
                    notify(4, "CrashGrid warning", alert.getString("message"))
                }
            }
        }
    }

    private fun notify(id: Int, title: String, text: String, action: Notification.Action? = null) {
        val builder = Notification.Builder(this, "alert").setContentTitle(title).setContentText(text)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
        action?.let { builder.addAction(it) }
        getSystemService(NotificationManager::class.java).notify(id, builder.build())
    }

    override fun onDestroy() {
        if (started) {
            getSystemService(SensorManager::class.java).unregisterListener(this)
            getSystemService(LocationManager::class.java).removeUpdates(this)
            handler.removeCallbacksAndMessages(null)
            stopAlarm()
            wakeLock?.release()
            network.execute { journey?.let { runCatching { api.call("PUT", "/journeys/$it/end") } } }
        }
        network.shutdown()
        thread.quitSafely()
        super.onDestroy()
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
    override fun onProviderEnabled(provider: String) = Unit
    override fun onProviderDisabled(provider: String) = Unit
    @Deprecated("needed below API 30")
    override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit

    companion object { const val ACTION_OK = "com.crashgrid.OK" }
}
