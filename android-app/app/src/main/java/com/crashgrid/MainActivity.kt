package com.crashgrid

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.widget.*

class MainActivity : Activity() {
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val api = Api(this)
        val layout = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(48, 96, 48, 48) }
        status = TextView(this).apply {
            text = "While a journey is active, CrashGrid reads motion sensors and shares your location " +
                "to warn you and others. Starting a journey means you agree. " +
                "Not a replacement for emergency services."
        }
        val email = EditText(this).apply { hint = "Email" }
        val password = EditText(this).apply {
            hint = "Password"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        layout.addView(status)
        layout.addView(email)
        layout.addView(password)
        fun button(label: String, action: () -> Unit) =
            layout.addView(Button(this).apply { text = label; setOnClickListener { action() } })
        button("Sign in") {
            Thread {
                val ok = runCatching { api.login(email.text.toString(), password.text.toString()) }.isSuccess
                runOnUiThread { status.text = if (ok) "Signed in" else "Sign-in failed" }
            }.start()
        }
        button("Start journey") {
            if (!api.signedIn) status.text = "Sign in first"
            else if (!hasLocation()) requestPermissions()
            else startForegroundService(Intent(this, DriveService::class.java))
        }
        button("I'M OK (cancel alarm)") {
            startService(Intent(this, DriveService::class.java).setAction(DriveService.ACTION_OK))
        }
        button("End journey") { stopService(Intent(this, DriveService::class.java)) }
        setContentView(layout)
    }

    private fun hasLocation() =
        checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private fun requestPermissions() {
        val wanted = mutableListOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
        if (Build.VERSION.SDK_INT >= 33) wanted += Manifest.permission.POST_NOTIFICATIONS
        requestPermissions(wanted.toTypedArray(), 1)
        status.text = "Grant permission, then tap Start journey again"
    }
}
