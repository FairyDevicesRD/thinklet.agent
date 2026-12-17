package ai.fd.thinklet.app.agent.data.config

import ai.fd.thinklet.app.agent.BuildConfig
import ai.fd.thinklet.app.agent.data.ws.ConnectionConfig
import android.util.Log
import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * 接続の設定。トークンは、`toString` に出さない。 `launchApps`: `launch_app` で起動を許すアプリ。デモでは、カメラを奪わない近接センサーのアプリだけ。
 * `recordingAudio`: 録画に音声を入れる。false なら、映像だけ。
 */
data class AgentConfig(
    val serverUrl: String,
    val deviceId: String,
    val deviceToken: String,
    val launchApps: List<String> = DEFAULT_LAUNCH_APPS,
    val recordingAudio: Boolean = true,
) {
    fun toConnectionConfig() = ConnectionConfig(serverUrl, deviceId, deviceToken)

    override fun toString(): String =
        "AgentConfig(serverUrl=$serverUrl, deviceId=$deviceId, deviceToken=••••, launchApps=$launchApps, recordingAudio=$recordingAudio)"

    companion object {
        /** `local.properties` から入れた `BuildConfig` の初期値。 */
        fun fromBuildConfig() =
            AgentConfig(
                serverUrl = BuildConfig.AGENT_SERVER_URL,
                deviceId = BuildConfig.AGENT_DEVICE_ID,
                deviceToken = BuildConfig.AGENT_DEVICE_TOKEN,
            )

        const val FILE_NAME = "agent_config.json"

        /** `launch_app` の既定の許可リスト。他のアプリが前面に出てカメラを奪うので、センサーだけのアプリにする。 */
        val DEFAULT_LAUNCH_APPS = listOf("proximitychecker")

        /** `launch_apps` に書けるアプリの名前(`AndroidAppLauncher` の一覧と同じ)。 */
        val KNOWN_LAUNCH_APPS = setOf("proximitychecker", "soundcompass", "camerarecorder")
    }
}

class ConfigException(message: String) : Exception(message)

/**
 * `agent_config.json` を読む。書いた項目だけが、`BuildConfig` の初期値を上書きする。 キー: `server_url`(`ws://` か
 * `wss://`)、`device_id`、`device_token`、`launch_apps`(起動を許すアプリの名前の配列)。知らないキーは無視する。
 */
object AgentConfigParser {
    private val json = Json

    fun parse(text: String, base: AgentConfig): AgentConfig {
        val root =
            try {
                json.parseToJsonElement(text).jsonObject
            } catch (e: Exception) {
                // 解析エラーの文章には、入力の抜粋(device_token など)が入る。ログと画面に出るので、入れない
                throw ConfigException(
                    "agent_config.json is not valid JSON (${e.javaClass.simpleName})"
                )
            }
        val serverUrl = root.string("server_url") ?: base.serverUrl
        if (!serverUrl.startsWith("ws://") && !serverUrl.startsWith("wss://")) {
            throw ConfigException("server_url must start with ws:// or wss://: $serverUrl")
        }
        // OkHttp が URL として解釈できないもの(ポートに文字、範囲外のポート、空白、ホストなし)は、接続の組み立てで
        // 例外になり、サービスが落ちる。ここで拒否して、直前の設定を保つ
        val httpUrl = ("http" + serverUrl.removePrefix("ws")).toHttpUrlOrNull()
        // OkHttp は、`://` の直後の余分なスラッシュ(`wss:///v1/ws`)を、ホスト `v1` として解釈する。貼り間違いなので、拒否する
        if (
            httpUrl == null ||
                httpUrl.host.isEmpty() ||
                serverUrl.substringAfter("://").startsWith("/")
        ) {
            throw ConfigException("server_url is not a valid URL: $serverUrl")
        }
        val deviceId =
            root.string("device_id")?.also { requireHeaderSafe("device_id", it) } ?: base.deviceId
        val deviceToken =
            root.string("device_token")?.also { requireHeaderSafe("device_token", it) }
                ?: base.deviceToken
        val launchApps = root["launch_apps"]?.let(::launchApps) ?: base.launchApps
        val recordingAudio = root["recording"]?.let(::recordingAudio) ?: base.recordingAudio
        return AgentConfig(serverUrl, deviceId, deviceToken, launchApps, recordingAudio)
    }

    /** `recording` はオブジェクト。`audio`(真偽値)だけ読む。書いていなければ null(初期値のまま)。 */
    private fun recordingAudio(element: JsonElement): Boolean? {
        val recording =
            element as? JsonObject ?: throw ConfigException("recording must be an object")
        val audio = recording["audio"] ?: return null
        val primitive = audio as? JsonPrimitive
        if (primitive == null || primitive.isString || primitive.booleanOrNull == null) {
            throw ConfigException("recording.audio must be true or false")
        }
        return primitive.booleanOrNull
    }

    private fun launchApps(element: JsonElement): List<String> {
        val array =
            element as? JsonArray
                ?: throw ConfigException("launch_apps must be an array of app names")
        return array.map { item ->
            val name =
                (item as? JsonPrimitive)?.takeIf { it.isString }?.content?.trim()
                    ?: throw ConfigException("launch_apps must contain strings only")
            if (name !in AgentConfig.KNOWN_LAUNCH_APPS) {
                throw ConfigException(
                    "launch_apps has an unknown app: $name (known: ${AgentConfig.KNOWN_LAUNCH_APPS.joinToString()})"
                )
            }
            name
        }
    }

    /** `Device-Id` と `Authorization` は HTTP ヘッダの値になる。ASCII の表示できる文字だけ(日本語や制御文字は、接続の組み立てで例外になる)。 */
    private fun requireHeaderSafe(key: String, value: String) {
        if (value.any { it < ' ' || it > '~' })
            throw ConfigException("$key must be ASCII (letters, digits and symbols only)")
    }

    /** 文字列の項目。無い・空白だけなら null。文字列でなければ例外。 */
    private fun JsonObject.string(key: String): String? {
        val element = this[key] ?: return null
        val primitive = element as? JsonPrimitive
        if (primitive == null || !primitive.isString) throw ConfigException("$key must be a string")
        return primitive.content.trim().ifEmpty { null }
    }
}

/**
 * 現在の設定。`agent_config.json`(アプリの外部ファイル領域に `adb push`)があれば、それを優先し、無ければ初期値。
 * 壊れたファイル(書き込み途中など)は、直前の正しい設定を保ち、`lastError` に残す(切り替わりを繰り返さない)。
 */
class ConfigStore(private val base: AgentConfig, private val fileProvider: () -> File?) {
    private val _error = MutableStateFlow<String?>(null)

    /** 設定ファイルが使えなかった理由(直前の設定を保っている)。画面に出す。トークンは含まない。直れば null。 */
    val error: StateFlow<String?> = _error

    val lastError: String?
        get() = _error.value

    private val _config = MutableStateFlow(load() ?: base)
    val config: StateFlow<AgentConfig> = _config

    /** ファイルを読み直す。設定が変わったら true(接続を張り直す)。 */
    fun reload(): Boolean {
        val loaded = load() ?: return false
        if (loaded == _config.value) return false
        _config.value = loaded
        return true
    }

    /** ファイルから設定を作る。ファイルが無ければ初期値。壊れていれば null(直前の設定を保つ)。 */
    private fun load(): AgentConfig? {
        val file = fileProvider()
        if (file == null || !file.isFile) {
            _error.value = null
            return base
        }
        return try {
            AgentConfigParser.parse(file.readText(), base).also { _error.value = null }
        } catch (e: Exception) {
            // 自前の ConfigException の文章だけを出す(他の例外の文章には、入力の中身が入りうる)
            val reason = (e as? ConfigException)?.message ?: e.javaClass.simpleName
            _error.value = reason
            Log.w(
                "AgentConfig",
                "agent_config.json ignored (keeping the previous settings): $reason",
            )
            null
        }
    }
}
