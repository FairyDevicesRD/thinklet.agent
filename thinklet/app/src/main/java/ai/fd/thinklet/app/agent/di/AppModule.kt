package ai.fd.thinklet.app.agent.di

import ai.fd.thinklet.app.agent.BuildConfig
import ai.fd.thinklet.app.agent.data.audio.AndroidAudioSession
import ai.fd.thinklet.app.agent.data.audio.AudioRecordMicSource
import ai.fd.thinklet.app.agent.data.audio.AudioTrackPlayback
import ai.fd.thinklet.app.agent.data.audio.CuePlayer
import ai.fd.thinklet.app.agent.data.audio.SharedMicSource
import ai.fd.thinklet.app.agent.data.audio.ToneCuePlayer
import ai.fd.thinklet.app.agent.data.camera.CameraXController
import ai.fd.thinklet.app.agent.data.camera.VideoSettings
import ai.fd.thinklet.app.agent.data.config.AgentConfig
import ai.fd.thinklet.app.agent.data.config.ConfigStore
import ai.fd.thinklet.app.agent.data.demo.DemoStore
import ai.fd.thinklet.app.agent.data.device.AndroidAppLauncher
import ai.fd.thinklet.app.agent.data.device.AndroidDeviceStatusRepository
import ai.fd.thinklet.app.agent.data.device.AndroidVolumeRepository
import ai.fd.thinklet.app.agent.data.led.LedController
import ai.fd.thinklet.app.agent.data.service.AgentController
import ai.fd.thinklet.app.agent.data.tts.JoseeVoicePrompter
import ai.fd.thinklet.app.agent.data.tts.VoicePrompter
import ai.fd.thinklet.app.agent.data.ws.AgentConnection
import ai.fd.thinklet.app.agent.data.ws.AgentWebSocketClient
import ai.fd.thinklet.app.agent.data.ws.ClientMessages
import ai.fd.thinklet.app.agent.data.ws.ToolDefinition
import ai.fd.thinklet.app.agent.domain.repository.SnapshotSender
import ai.fd.thinklet.app.agent.domain.tool.GetDeviceStatusTool
import ai.fd.thinklet.app.agent.domain.tool.LaunchAppTool
import ai.fd.thinklet.app.agent.domain.tool.SetVolumeTool
import ai.fd.thinklet.app.agent.domain.tool.StartRecordingTool
import ai.fd.thinklet.app.agent.domain.tool.StopRecordingTool
import ai.fd.thinklet.app.agent.domain.tool.TakePhotoTool
import ai.fd.thinklet.app.agent.domain.tool.TakeSnapshotTool
import ai.fd.thinklet.app.agent.domain.tool.ToolRegistry
import ai.fd.thinklet.app.agent.domain.tool.VolumeStepTool
import android.content.Context
import android.media.AudioManager
import dagger.Lazy
import dagger.Module
import dagger.Provides
import dagger.hilt.InstallIn
import dagger.hilt.android.qualifiers.ApplicationContext
import dagger.hilt.components.SingletonComponent
import java.io.File
import java.util.concurrent.TimeUnit
import javax.inject.Singleton
import kotlinx.coroutines.Dispatchers
import okhttp3.OkHttpClient

@Module
@InstallIn(SingletonComponent::class)
object AppModule {
    /** カメラが出せる JPEG の長辺の上限としてサーバーに宣言する値(`hello.capabilities.camera.max_edge`)。 */
    private const val CAMERA_MAX_EDGE = VideoSettings.CAMERA_MAX_EDGE

    /** クライアントからの WebSocket ping の間隔(サーバーの ping は 20 秒間隔。`protocol/01-protocol.md` §1)。 */
    private const val PING_INTERVAL_SECONDS = 20L

    @Provides @Singleton fun videoSettings(): VideoSettings = VideoSettings()

    @Provides
    @Singleton
    fun cameraController(
        @ApplicationContext context: Context,
        settings: VideoSettings,
        mic: SharedMicSource,
        configStore: ConfigStore,
    ): CameraXController {
        val led = LedController(context)
        return CameraXController(
            context,
            settings,
            setLed = led::setCameraLed,
            recordingMic = mic,
            recordingAudioEnabled = { configStore.config.value.recordingAudio },
        )
    }

    /** 接続の設定。`agent_config.json`(外部ファイル領域)があれば、`BuildConfig` の初期値より優先する。 */
    @Provides
    @Singleton
    fun configStore(@ApplicationContext context: Context): ConfigStore =
        ConfigStore(AgentConfig.fromBuildConfig()) {
            context.getExternalFilesDir(null)?.let { File(it, AgentConfig.FILE_NAME) }
        }

    @Provides
    @Singleton
    fun toolRegistry(
        @ApplicationContext context: Context,
        camera: CameraXController,
        connection: AgentConnection,
        configStore: ConfigStore,
    ): ToolRegistry {
        val volume = AndroidVolumeRepository(context.getSystemService(AudioManager::class.java))
        return ToolRegistry(
            listOf(
                SetVolumeTool(volume),
                VolumeStepTool(volume, up = true),
                VolumeStepTool(volume, up = false),
                GetDeviceStatusTool(AndroidDeviceStatusRepository(context), volume),
                LaunchAppTool(AndroidAppLauncher(context) { configStore.config.value.launchApps }),
                TakeSnapshotTool(camera, SnapshotSender(connection::sendSnapshot)),
                TakePhotoTool(camera),
                StartRecordingTool(camera),
                StopRecordingTool(camera),
            )
        )
    }

    @Provides
    @Singleton
    fun agentConnection(configStore: ConfigStore, tools: Lazy<ToolRegistry>): AgentConnection =
        AgentWebSocketClient(
            // クライアントからも ping を送る。サーバーの ping(20秒間隔)は、サーバーが切れを検知する仕組みで、サーバー→クライアントの
            // 経路が無言で途切れたとき(サーバー PC のスリープ、上流だけの断)は、クライアントには何も届かず、待機のまま固まる。
            // pong が来なければ、OkHttp が失敗として扱い、再接続と音声案内の経路に乗る
            okHttpClient =
                OkHttpClient.Builder()
                    .readTimeout(0, TimeUnit.MILLISECONDS)
                    .pingInterval(PING_INTERVAL_SECONDS, TimeUnit.SECONDS)
                    .build(),
            config = { configStore.config.value.toConnectionConfig() },
            // 登録したツールを、`hello.tools` で宣言する(`take_snapshot` などカメラのツールを含む)
            helloProvider = { connectionConfig ->
                ClientMessages.hello(
                    deviceId = connectionConfig.deviceId,
                    appVersion = BuildConfig.VERSION_NAME,
                    maxEdge = CAMERA_MAX_EDGE,
                    // ToolRegistry は、スナップショットの送信のために接続に依存する。hello を組み立てる接続時まで、解決を遅らせる
                    tools =
                        tools.get().tools.map {
                            ToolDefinition(it.name, it.description, it.remote, it.parametersSchema)
                        },
                )
            },
        )

    @Provides
    @Singleton
    fun cuePlayer(@ApplicationContext context: Context): CuePlayer =
        ToneCuePlayer(context.getSystemService(AudioManager::class.java))

    @Provides @Singleton fun demoStore(): DemoStore = DemoStore()

    @Provides
    @Singleton
    fun voicePrompter(@ApplicationContext context: Context): VoicePrompter =
        JoseeVoicePrompter(context)

    /** マイクは、会話と録画で1本を分け合う。 */
    @Provides
    @Singleton
    fun sharedMic(@ApplicationContext context: Context): SharedMicSource =
        SharedMicSource(AudioRecordMicSource(context))

    @Provides
    @Singleton
    fun agentController(
        @ApplicationContext context: Context,
        connection: AgentConnection,
        cues: CuePlayer,
        tools: ToolRegistry,
        camera: CameraXController,
        videoSettings: VideoSettings,
        voice: VoicePrompter,
        demo: DemoStore,
        mic: SharedMicSource,
    ): AgentController =
        AgentController(
            connection = connection,
            mic = mic,
            playback = AudioTrackPlayback(),
            audioSession = AndroidAudioSession(context.getSystemService(AudioManager::class.java)),
            cues = cues,
            tools = tools,
            videoStream = camera,
            videoSettings = videoSettings,
            voice = voice,
            demo = demo,
            toolContext = Dispatchers.Default,
        )
}
