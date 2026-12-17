package ai.fd.thinklet.app.agent.data.camera

import ai.fd.thinklet.app.agent.data.audio.RecordingMic
import ai.fd.thinklet.app.agent.data.camera.recording.RecordingEnd
import ai.fd.thinklet.app.agent.data.camera.recording.RecordingLimits
import ai.fd.thinklet.app.agent.data.camera.recording.RecordingPipeline
import ai.fd.thinklet.app.agent.data.camera.recording.VideoEncoder
import ai.fd.thinklet.app.agent.domain.repository.CameraGateway
import ai.fd.thinklet.app.agent.domain.repository.RecordingResult
import ai.fd.thinklet.app.agent.domain.repository.RecordingStart
import ai.fd.thinklet.app.agent.domain.repository.SavedFile
import android.content.Context
import android.os.SystemClock
import android.util.Log
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.SurfaceRequest
import androidx.camera.core.UseCaseGroup
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import java.io.File
import java.util.concurrent.Executors
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout

/**
 * サービスのライフサイクルに結びつけた CameraX(実機で確認した構成)。 解析・録画(`Preview` の出力を、自前の H.264 エンコーダーへ)・静止画の3つを、1回の
 * `bindToLifecycle` でまとめてバインドする。 カメラを使う理由(`CameraReason`)が1つでもある間はバインドして LED を点灯し、すべて止まったら解除して消灯する。
 * CameraX の操作は、メインスレッドで行う。
 */
class CameraXController(
    private val context: Context,
    private val settings: VideoSettings,
    setLed: (Boolean) -> Unit,
    /** 録画の音声に使う、会話と共有したマイク。 */
    private val recordingMic: RecordingMic,
    /** 設定 `recording.audio`。false なら、録画は映像だけ。 */
    private val recordingAudioEnabled: () -> Boolean,
) : CameraGateway, VideoStreamPort {
    private val usage = CameraUsage(setLed)
    private val mutex = Mutex()
    private val analysisExecutor = Executors.newSingleThreadExecutor()
    private val warmUpScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private var owner: LifecycleOwner? = null
    private var provider: ProcessCameraProvider? = null
    private var bound = false

    private val analysis: ImageAnalysis =
        ImageAnalysis.Builder()
            .setResolutionSelector(closestTo(Size(ANALYSIS_WIDTH, ANALYSIS_HEIGHT)))
            .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
            .build()
    // 録画の映像は、`Preview` の出力を、動かしっぱなしの H.264 エンコーダーに渡す(CameraX の `VideoCapture` は使わない。
    // 音声を、会話のマイクと一緒に、自前で符号化するため)。
    private val preview: Preview =
        Preview.Builder().setResolutionSelector(closestTo(Size(VIDEO_WIDTH, VIDEO_HEIGHT))).build()
    @Volatile private var videoEncoder: VideoEncoder? = null

    // 旧 API の setTargetResolution は効かず、640x480 になる。ResolutionSelector で指定する
    private val image: ImageCapture =
        ImageCapture.Builder()
            .setResolutionSelector(closestTo(Size(SNAPSHOT_WIDTH, SNAPSHOT_HEIGHT)))
            .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
            .build()

    // ストリームの開始と停止は、呼ばれた順に実行する(1本のスレッドで直列化)
    private val streamDispatcher = Executors.newSingleThreadExecutor().asCoroutineDispatcher()
    private val streamScope = CoroutineScope(SupervisorJob() + streamDispatcher)

    private val recordingMutex = Mutex()
    private val cleanupScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private var pipeline: RecordingPipeline? = null
    private var recordingToken: Any? = null
    private var recordingStartedMs = 0L
    private var recordingFile: File? = null
    @Volatile private var videoRotation = 0

    /** `AgentService` が、サービスの開始時に結びつける。 */
    fun attach(lifecycleOwner: LifecycleOwner) {
        owner = lifecycleOwner
        // カメラの初期化に、初回は約7秒かかる(実機で確認)。最初のツールの呼び出しで待たせないよう、先に済ませる
        warmUpScope.launch {
            runCatching {
                    mutex.withLock {
                        if (provider == null)
                            provider = withContext(Dispatchers.Main) { awaitProvider() }
                    }
                }
                .onFailure {
                    Log.w(TAG, "camera provider warm-up failed: ${it.javaClass.simpleName}")
                }
        }
    }

    /** サービスの終了時。録画中なら止めて、カメラを解放する。 新しいサービスが、すでに `attach` していたら(古いサービスの後始末が遅れて届いたとき)、結びつけを外さない。 */
    suspend fun detach(lifecycleOwner: LifecycleOwner) {
        if (pipeline != null) runCatching { stopRecording() }
        if (owner !== lifecycleOwner) return
        mutex.withLock {
            usage.releaseAll()
            unbind()
        }
        if (owner === lifecycleOwner) owner = null
    }

    /**
     * `start()` と `stop()` のたびに進める世代。`stop()` は、すぐ(同期的に)進めるので、停止の後に、 投入済みのフレームや、まだ始まっていない `start()`
     * が、`0x03` を出さない(`conversation.stop` の後に送らない)。
     */
    @Volatile private var streamGeneration = 0
    private var streamHeld = false

    override fun start(onFrame: (ByteArray) -> Unit) {
        val generation = ++streamGeneration
        streamScope.launch {
            if (generation != streamGeneration) return@launch // 始まる前に、止められた
            try {
                acquire(CameraReason.Stream)
                streamHeld = true
            } catch (e: Exception) {
                Log.w(
                    TAG,
                    "video stream could not start (conversation continues without video): ${e.javaClass.simpleName}",
                )
                return@launch
            }
            if (generation != streamGeneration) { // acquire の間に、止められた
                releaseStream()
                return@launch
            }
            val limits = settings.limits
            val sampler = FrameSampler(limits.fps ?: VideoSettings.DEFAULT_FPS)
            val maxEdge = settings.streamMaxEdge
            analysis.setAnalyzer(analysisExecutor) { frame ->
                try {
                    if (
                        generation == streamGeneration &&
                            sampler.shouldSend(SystemClock.elapsedRealtime())
                    ) {
                        onFrame(
                            Jpegs.encode(
                                frame.toBitmap(),
                                frame.imageInfo.rotationDegrees,
                                maxEdge,
                                limits.jpegQuality,
                            )
                        )
                    }
                } catch (e: Exception) {
                    Log.w(TAG, "video frame dropped: ${e.javaClass.simpleName}")
                } finally {
                    frame.close()
                }
            }
            Log.i(
                TAG,
                "video stream start fps=${limits.fps ?: VideoSettings.DEFAULT_FPS} maxEdge=$maxEdge quality=${limits.jpegQuality}",
            )
        }
    }

    override fun stop() {
        streamGeneration++ // すぐ止める(この後に、フレームを送らない)
        streamScope.launch { releaseStream() }
    }

    /** ストリームのカメラの使用を手放す。二重に呼ばれても、1回分だけ手放す(`streamScope` の中で呼ぶ)。 */
    private suspend fun releaseStream() {
        analysis.setAnalyzer(analysisExecutor) { frame -> frame.close() } // 撮影のために、アナライザーは外さない
        if (!streamHeld) return
        streamHeld = false
        release(CameraReason.Stream)
        Log.i(TAG, "video stream stop")
    }

    override suspend fun takeSnapshot(): ByteArray =
        using(CameraReason.Photo) {
            Log.i(TAG, "snapshot: capturing")
            val captured = capture()
            Log.i(
                TAG,
                "snapshot: captured ${captured.width}x${captured.height} rotation=${captured.imageInfo.rotationDegrees}",
            )
            try {
                val bytes =
                    captured.planes[0].buffer.let { buffer ->
                        ByteArray(buffer.remaining()).also { buffer.get(it) }
                    }
                Jpegs.fromJpeg(
                    bytes,
                    captured.imageInfo.rotationDegrees,
                    settings.snapshotMaxEdge,
                    SNAPSHOT_QUALITY,
                )
            } finally {
                captured.close()
            }
        }

    override suspend fun takePhoto(): SavedFile =
        using(CameraReason.Photo) {
            val file = File(outputDir("photos"), "photo_${System.currentTimeMillis()}.jpg")
            withContext(Dispatchers.Main) {
                suspendCancellableCoroutine { cont ->
                    image.takePicture(
                        ImageCapture.OutputFileOptions.Builder(file).build(),
                        ContextCompat.getMainExecutor(context),
                        object : ImageCapture.OnImageSavedCallback {
                            override fun onImageSaved(output: ImageCapture.OutputFileResults) {
                                if (cont.isActive) cont.resume(Unit)
                            }

                            override fun onError(exception: ImageCaptureException) {
                                if (cont.isActive) cont.resumeWithException(exception)
                            }
                        },
                    )
                }
            }
            SavedFile(file.absolutePath, file.length())
        }

    // 録画の開始・停止・自然終了の後始末は、1つずつ行う(重なった `start_recording` で、互いを壊さない)
    override suspend fun startRecording(): RecordingStart =
        recordingMutex.withLock {
            check(pipeline == null) { "already recording" }
            acquire(CameraReason.Recording)
            try {
                val encoder = awaitVideoEncoder()
                val file = File(outputDir("recordings"), "rec_${System.currentTimeMillis()}.mp4")
                val token = Any()
                // 時間とサイズに上限を付ける(止め忘れや、接続断のあいだに、端末の容量を使い切らない)
                val started =
                    RecordingPipeline(
                        file = file,
                        videoEncoder = encoder,
                        rotationDegrees = videoRotation,
                        mic = if (recordingAudioEnabled()) recordingMic else null,
                        limits = RecordingLimits(MAX_RECORDING_MS * 1_000L, MAX_RECORDING_BYTES),
                        onEnded = { reason -> onRecordingEnded(token, reason) },
                    )
                val audio = started.start()
                pipeline = started
                recordingToken = token
                recordingFile = file
                recordingStartedMs = System.currentTimeMillis()
                RecordingStart(file.absolutePath, audio)
            } catch (e: Exception) {
                withContext(NonCancellable) { release(CameraReason.Recording) }
                throw e
            }
        }

    override suspend fun stopRecording(): RecordingResult =
        recordingMutex.withLock {
            val active = pipeline ?: error("not recording")
            val file = recordingFile!!
            try {
                // ファイルを閉じる(残りの符号化を待つ)。メインスレッドを塞がない
                val stats =
                    withTimeout(STOP_RECORDING_TIMEOUT_MS) {
                        withContext(Dispatchers.IO) { active.stop() }
                    }
                RecordingResult(file.absolutePath, stats.durationMs, file.length(), stats.audio)
            } finally {
                withContext(NonCancellable) { endRecording() }
            }
        }

    /** 録画が、`stop_recording` 以外で終わった(時間・サイズの上限、書き込みの失敗)。ファイルを閉じて、状態を戻して、カメラを手放す。 */
    private fun onRecordingEnded(token: Any, reason: RecordingEnd) {
        cleanupScope.launch {
            recordingMutex.withLock {
                if (recordingToken === token) {
                    Log.w(TAG, "recording ended by itself: $reason")
                    runCatching { withContext(Dispatchers.IO) { pipeline?.stop() } }
                    endRecording()
                }
            }
        }
    }

    /** 録画の状態を消して、カメラの使用を手放す(`recordingMutex` の中で呼ぶ)。 */
    private suspend fun endRecording() {
        if (pipeline == null) return
        pipeline = null
        recordingToken = null
        recordingFile = null
        release(CameraReason.Recording)
    }

    /** バインドの直後は、`Preview` の Surface 要求が届くまで、少し待つ(エンコーダーは、そこで作る)。 */
    private suspend fun awaitVideoEncoder(): VideoEncoder {
        val deadline = SystemClock.elapsedRealtime() + ENCODER_WAIT_MS
        while (SystemClock.elapsedRealtime() < deadline) {
            videoEncoder?.let {
                return it
            }
            delay(ENCODER_POLL_MS)
        }
        error("video encoder is not ready")
    }

    // ---- カメラのバインド(使う理由があるあいだだけ) ----

    private suspend fun <T> using(reason: CameraReason, block: suspend () -> T): T {
        acquire(reason)
        try {
            return block()
        } finally {
            // キャンセル(ツールのタイムアウト、サービスの停止)でも、LED とカメラのバインドを、確実に戻す
            withContext(NonCancellable) { release(reason) }
        }
    }

    private suspend fun acquire(reason: CameraReason) {
        mutex.withLock {
            usage.acquire(reason)
            try {
                ensureBound()
            } catch (e: Exception) {
                usage.release(reason)
                throw e
            }
        }
    }

    private suspend fun release(reason: CameraReason) {
        mutex.withLock {
            usage.release(reason)
            if (!usage.isActive) unbind()
        }
    }

    private suspend fun ensureBound() {
        if (bound) return
        val lifecycleOwner = owner ?: error("camera is not attached to a lifecycle")
        withContext(Dispatchers.Main) {
            val cameraProvider = provider ?: awaitProvider().also { provider = it }
            // 解析にアナライザーが無いと、撮影が完了しない(実機で確認した挙動)。
            // ストリーム以外のときは、フレームを捨てるだけのアナライザーを付ける
            analysis.setAnalyzer(analysisExecutor) { frame -> frame.close() }
            preview.setSurfaceProvider(ContextCompat.getMainExecutor(context)) { request ->
                provideVideoSurface(request)
            }
            cameraProvider.unbindAll()
            cameraProvider.bindToLifecycle(
                lifecycleOwner,
                CameraSelector.DEFAULT_BACK_CAMERA,
                UseCaseGroup.Builder()
                    .addUseCase(analysis)
                    .addUseCase(preview)
                    .addUseCase(image)
                    .build(),
            )
            bound = true
        }
        // バインド直後は、露出が定まるまで少し待つ
        delay(WARMUP_MS)
    }

    /** `Preview` の出力先として、エンコーダーの入力 Surface を渡す。バインドが解けたら(Surface が不要になったら)、エンコーダーを解放する。 */
    private fun provideVideoSurface(request: SurfaceRequest) {
        // 古いエンコーダーを先に手放す(ハードウェアのエンコーダーは数が限られる)
        videoEncoder?.release()
        videoEncoder = null
        val encoder =
            try {
                VideoEncoder(request.resolution)
            } catch (e: Exception) {
                Log.w(
                    TAG,
                    "video encoder could not start: ${e.javaClass.simpleName}: ${e.message}",
                    e,
                )
                request.willNotProvideSurface()
                return
            }
        videoEncoder = encoder
        // 録画のあいだに、カメラのセッションが作り直された(新しい Surface 要求)ら、録画を新しいエンコーダーにつなぎ直す
        pipeline?.let { encoder.attach(it) }
        request.setTransformationInfoListener(ContextCompat.getMainExecutor(context)) { info ->
            videoRotation = info.rotationDegrees
        }
        runCatching {
            val source =
                (context.getSystemService(android.hardware.camera2.CameraManager::class.java))
                    .getCameraCharacteristics("0")
                    .get(
                        android.hardware.camera2.CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE
                    )
            Log.i(TAG, "sensor timestamp source=$source (0=unknown/monotonic, 1=realtime/boottime)")
        }
        request.provideSurface(encoder.inputSurface, ContextCompat.getMainExecutor(context)) {
            if (videoEncoder === encoder) videoEncoder = null
            encoder.release()
        }
        Log.i(TAG, "preview surface provided ${request.resolution}")
    }

    private suspend fun unbind() {
        if (!bound) return
        withContext(Dispatchers.Main) { provider?.unbindAll() }
        bound = false
    }

    private suspend fun awaitProvider(): ProcessCameraProvider =
        suspendCancellableCoroutine { cont ->
            val future = ProcessCameraProvider.getInstance(context)
            future.addListener(
                { if (cont.isActive) cont.resumeWith(runCatching { future.get() }) },
                ContextCompat.getMainExecutor(context),
            )
        }

    private suspend fun capture(): ImageProxy =
        withContext(Dispatchers.Main) {
            suspendCancellableCoroutine { cont ->
                image.takePicture(
                    ContextCompat.getMainExecutor(context),
                    object : ImageCapture.OnImageCapturedCallback() {
                        override fun onCaptureSuccess(image: ImageProxy) {
                            // 待ち手がキャンセル済みなら、受け取る人がいないので、閉じる
                            if (cont.isActive) cont.resume(image) else image.close()
                        }

                        override fun onError(exception: ImageCaptureException) {
                            if (cont.isActive) cont.resumeWithException(exception)
                        }
                    },
                )
            }
        }

    private fun outputDir(name: String): File =
        File(context.getExternalFilesDir(null) ?: context.filesDir, name).also { it.mkdirs() }

    private fun closestTo(size: Size): ResolutionSelector =
        ResolutionSelector.Builder()
            .setResolutionStrategy(
                ResolutionStrategy(size, ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER)
            )
            .build()

    private companion object {
        const val TAG = "AgentCamera"
        const val ANALYSIS_WIDTH = 640
        const val ANALYSIS_HEIGHT = 480
        const val SNAPSHOT_WIDTH = 1280
        const val SNAPSHOT_HEIGHT = 960
        const val SNAPSHOT_QUALITY = 85
        const val WARMUP_MS = 600L
        const val ENCODER_WAIT_MS = 3_000L
        const val ENCODER_POLL_MS = 50L
        // Preview の解像度。720x480(3:2)は、4:3 のセンサーで、Preview には選べない(800x600 になる)ので、4:3 で指定する
        const val VIDEO_WIDTH = 800
        const val VIDEO_HEIGHT = 600

        /** 録画の上限(止め忘れ、接続断のあいだの容量の使い切りを防ぐ)。約 250KB/秒なので、10分で約 150MB。 */
        const val MAX_RECORDING_MS = 10 * 60 * 1000L
        const val MAX_RECORDING_BYTES = 300L * 1024 * 1024
        const val STOP_RECORDING_TIMEOUT_MS = 10_000L
    }
}
