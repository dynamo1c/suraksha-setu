package org.surakshasetu.app.data

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Tiny HTTP client on HttpURLConnection (no extra library: smaller APK). Android's
 * HttpURLConnection already asks for gzip and unzips it, which the server uses for bodies >= 1 KB.
 */
class Api(private val baseUrl: () -> String, private val token: () -> String?,
          private val tokenHeader: String = "X-Citizen-Token",     // the rescue team app sends X-Team-Token
          private val onClock: ((Long, Double) -> Unit)? = null) {  // every answer's X-Clock: server ms; replay speed

    class Response(val code: Int, val body: String, val etag: String?)

    /** HTTP error with a status code (401 = our token is unknown, e.g. the server DB was reset). */
    class HttpError(val code: Int, message: String) : IOException("HTTP $code: $message")

    fun get(path: String, etag: String? = null, readTimeoutMs: Int = 15_000): Response =
        call("GET", path, null, null, etag, readTimeoutMs)

    fun delete(path: String): Response = call("DELETE", path, null, null, null)

    fun postJson(path: String, json: String): Response =
        call("POST", path, json.toByteArray(), "application/json", null)

    fun putJson(path: String, json: String): Response =
        call("PUT", path, json.toByteArray(), "application/json", null)

    fun postBytes(path: String, bytes: ByteArray): Response =
        call("POST", path, bytes, "application/octet-stream", null)

    private fun call(method: String, path: String, body: ByteArray?, type: String?, etag: String?,
                     readTimeoutMs: Int = 15_000): Response {
        val c = URL(baseUrl() + path).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = 8_000          // a dead network should fail fast, then SMS takes over
            c.readTimeout = readTimeoutMs
            c.useCaches = false
            token()?.let { c.setRequestProperty(tokenHeader, it) }
            etag?.let { c.setRequestProperty("If-None-Match", it) }
            if (body != null) {
                c.doOutput = true
                c.setRequestProperty("Content-Type", type)
                c.setFixedLengthStreamingMode(body.size)
                c.outputStream.use { it.write(body) }
            }
            val code = c.responseCode
            c.getHeaderField("X-Clock")?.split(';')?.let { p ->
                val ms = p.getOrNull(0)?.toLongOrNull()
                if (ms != null && ms > 0) onClock?.invoke(ms, p.getOrNull(1)?.toDoubleOrNull() ?: Double.NaN)
            }
            if (code == 304) return Response(304, "", etag)
            val stream = if (code >= 400) c.errorStream else c.inputStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code >= 400) throw HttpError(code, text.take(200))
            return Response(code, text, c.getHeaderField("ETag"))
        } finally {
            c.disconnect()
        }
    }
}
