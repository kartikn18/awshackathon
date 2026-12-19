package com.crashgrid

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Blocking calls: use off the main thread. */
class Api(context: Context) {
    private val prefs = context.getSharedPreferences("auth", Context.MODE_PRIVATE)

    val signedIn get() = prefs.contains("refresh")

    fun login(email: String, password: String) = authenticate(
        "USER_PASSWORD_AUTH", JSONObject().put("USERNAME", email).put("PASSWORD", password))

    private fun authenticate(flow: String, params: JSONObject) {
        val body = JSONObject().put("AuthFlow", flow).put("ClientId", BuildConfig.CG_CLIENT_ID)
            .put("AuthParameters", params)
        val (code, text) = http("https://cognito-idp.${BuildConfig.CG_REGION}.amazonaws.com/", "POST",
            body.toString().toByteArray(), mapOf(
                "Content-Type" to "application/x-amz-json-1.1",
                "X-Amz-Target" to "AWSCognitoIdentityProviderService.InitiateAuth"))
        check(code == 200) { "Sign-in failed" }
        val result = JSONObject(text).getJSONObject("AuthenticationResult")
        val edit = prefs.edit().putString("id", result.getString("IdToken"))
        if (result.has("RefreshToken")) edit.putString("refresh", result.getString("RefreshToken"))
        edit.apply()
    }

    fun call(method: String, path: String, body: JSONObject = JSONObject()): JSONObject {
        fun send() = http(BuildConfig.CG_API + path, method, body.toString().toByteArray(),
            mapOf("Content-Type" to "application/json", "Authorization" to prefs.getString("id", "")!!))
        var (code, text) = send()
        if (code == 401) {
            authenticate("REFRESH_TOKEN_AUTH",
                JSONObject().put("REFRESH_TOKEN", prefs.getString("refresh", "")))
            send().let { code = it.first; text = it.second }
        }
        check(code == 200) { "$method $path -> $code" }
        return JSONObject(text)
    }

    fun upload(url: String, bytes: ByteArray) {
        check(http(url, "PUT", bytes, emptyMap()).first == 200) { "upload failed" }
    }

    private fun http(url: String, method: String, body: ByteArray, headers: Map<String, String>): Pair<Int, String> {
        val c = URL(url).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 10_000
            c.readTimeout = 10_000
            headers.forEach { (k, v) -> c.setRequestProperty(k, v) }
            c.doOutput = true
            c.outputStream.use { it.write(body) }
            val code = c.responseCode
            val stream = if (code < 400) c.inputStream else c.errorStream
            return code to (stream?.bufferedReader()?.use { it.readText() } ?: "")
        } finally {
            c.disconnect()
        }
    }
}
