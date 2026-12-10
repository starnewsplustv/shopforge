package com.lawless.shopforge.field

// NOT COMPILED YET (no Android SDK in the build sandbox). The capture logic lives in :core, which is
// built and tested on the JVM; this file is only the UI and Android plumbing around it.

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.work.*
import com.lawless.shopforge.core.CaptureStore
import com.lawless.shopforge.core.HttpTransport
import com.lawless.shopforge.core.SyncEngine
import com.lawless.shopforge.core.SpokenLength
import com.lawless.shopforge.core.Units
import android.content.Intent
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import kotlinx.serialization.json.*
import java.io.File
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {
    private val store by lazy { CaptureStore(File(filesDir, "shopforge")) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SyncWorker.schedule(this)  // drains the queue whenever the network returns, survives force quit and reboot
        setContent { MaterialTheme { CaptureScreen(store) } }
    }
}

@Composable
fun CaptureScreen(store: CaptureStore) {
    var captureId by remember { mutableStateOf<String?>(null) }
    var jobId by remember { mutableStateOf("") }
    var label by remember { mutableStateOf("") }
    var entered by remember { mutableStateOf("") }
    var unit by remember { mutableStateOf("in") }
    var message by remember { mutableStateOf("") }
    // pilot: how each value was entered (typed vs voice-assisted), how long it took and how often it was changed
    var method by remember { mutableStateOf("typed") }
    var heard by remember { mutableStateOf<String?>(null) }
    var openedAt by remember { mutableStateOf<Long?>(null) }
    var edits by remember { mutableStateOf(0) }
    val listen = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val said = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: return@rememberLauncherForActivityResult
        val h = SpokenLength.parse(said)
        heard = said; method = "voice_assisted"; if (openedAt == null) openedAt = System.nanoTime()
        if (h == null) message = "Heard \"$said\". Couldn't read one length; type it or try again."
        else { if (entered.isNotBlank()) edits++; entered = h.enteredText; h.unit?.let { unit = it } ?: run { message = "Which unit? Tap in or mm." } }
    }
    val preview = runCatching { if (entered.isBlank()) null else Units.toMm(entered, unit) }
    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Queued for upload: ${store.pending().size}")
        if (captureId == null) {
            OutlinedTextField(jobId, { jobId = it }, label = { Text("Job ID (scan the job QR)") })
            Button(onClick = {
                captureId = store.begin(jobId.trim(), buildJsonObject {
                    put("platform", "android"); put("model", android.os.Build.MODEL); put("app_version", "0.3.0")
                    putJsonObject("capabilities") { put("arcore", true); put("depth", false); put("lidar", false) }
                })
            }, enabled = jobId.isNotBlank()) { Text("Start capture") }
        } else {
            // Photo: CameraX ImageCapture -> JPEG bytes -> store.addPhoto (strips EXIF before writing). Omitted here.
            OutlinedTextField(label, { label = it }, label = { Text("What did you measure?") })
            Row {
                OutlinedTextField(entered, { if (openedAt == null) openedAt = System.nanoTime(); if (entered.isNotBlank()) edits++; entered = it },
                    label = { Text("Value (e.g. 12-5/8)") }, modifier = Modifier.weight(1f))
                IconButton(onClick = {
                    listen.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                        .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true))
                }) { Text("🎤") }
                listOf("in", "mm").forEach { u -> FilterChip(unit == u, { unit = u }, { Text(u) }) }
            }
            Text(preview?.getOrNull()?.let { "= %.3f mm".format(it) } ?: if (entered.isBlank()) "" else "Can't read that length")
            Button(onClick = {
                store.addMeasurement(captureId!!, buildJsonObject {
                    put("measurement_id", UUID.randomUUID().toString()); put("label", label); put("entered_text", entered)
                    put("entered_unit", unit); put("source_type", "manual_tape"); put("created_at", Instant.now().toString())
                    putJsonObject("entry") {
                        put("method", method); put("edits", edits)
                        openedAt?.let { put("seconds", (System.nanoTime() - it) / 1e9) }
                        heard?.let { put("heard_text", it.take(200)) }
                    }
                })
                message = "Saved on the phone"; label = ""; entered = ""; method = "typed"; heard = null; openedAt = null; edits = 0
            }, enabled = preview?.isSuccess == true && label.isNotBlank()) { Text("Save measurement") }
            Button(onClick = { store.seal(captureId!!); captureId = null; message = "Done. Uploads when online." }) { Text("Done") }
        }
        Text(message)
    }
}

class SyncWorker(ctx: android.content.Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val store = CaptureStore(File(applicationContext.filesDir, "shopforge"))
        val token = TokenStore.get(applicationContext) ?: return Result.retry()
        val r = SyncEngine(store, HttpTransport(BuildConfig.API_BASE, token)).syncAll()
        return if (r.failed.isEmpty()) Result.success() else Result.retry()
    }

    companion object {
        fun schedule(ctx: android.content.Context) {
            val req = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork("capture-sync", ExistingPeriodicWorkPolicy.KEEP, req)
            WorkManager.getInstance(ctx).enqueueUniqueWork("capture-sync-now", ExistingWorkPolicy.KEEP,
                OneTimeWorkRequestBuilder<SyncWorker>().setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()).build())
        }
    }
}

/** Placeholder: the pilot will sign the tech in against the shop server and keep the token in EncryptedSharedPreferences. */
object TokenStore { fun get(ctx: android.content.Context): String? = ctx.getSharedPreferences("auth", 0).getString("token", null) }
