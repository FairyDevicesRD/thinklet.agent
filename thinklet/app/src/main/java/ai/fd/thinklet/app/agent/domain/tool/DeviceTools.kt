package ai.fd.thinklet.app.agent.domain.tool

import ai.fd.thinklet.app.agent.domain.repository.AppLauncher
import ai.fd.thinklet.app.agent.domain.repository.DeviceStatusRepository
import ai.fd.thinklet.app.agent.domain.repository.VolumeRepository
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import kotlin.math.floor
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.put

private val emptySchema: JsonObject = buildJsonObject {
    put("type", "object")
    put("properties", JsonObject(emptyMap()))
}

private fun levelResult(level: Int) = ToolResult.Ok(buildJsonObject { put("level", level) })

class SetVolumeTool(private val volume: VolumeRepository) : AgentTool {
    override val name = "set_volume"
    override val description = "端末の音量を0〜100%で設定する"
    override val remote = true
    override val parametersSchema: JsonObject = buildJsonObject {
        put("type", "object")
        put(
            "properties",
            buildJsonObject {
                put(
                    "level",
                    buildJsonObject {
                        put("type", "integer")
                        put("minimum", 0)
                        put("maximum", 100)
                    },
                )
            },
        )
        put("required", buildJsonArray { add(JsonPrimitive("level")) })
    }

    override suspend fun execute(args: JsonObject): ToolResult {
        val level =
            integerOrNull(args["level"])
                ?: return ToolResult.Error("level must be an integer between 0 and 100")
        if (level !in 0..100) return ToolResult.Error("level must be between 0 and 100: $level")
        return levelResult(volume.setLevel(level))
    }
}

/** JSON の数値を整数として読む。`30.0` のような整数値の小数は受け付ける。文字列、null、真偽値、小数、NaN、Int を超える値は null。 */
private fun integerOrNull(element: JsonElement?): Int? {
    val primitive = element as? JsonPrimitive ?: return null
    if (primitive.isString) return null
    val value = primitive.doubleOrNull ?: return null
    if (value != floor(value) || value < Int.MIN_VALUE || value > Int.MAX_VALUE) return null
    return value.toInt()
}

class VolumeStepTool(private val volume: VolumeRepository, private val up: Boolean) : AgentTool {
    override val name = if (up) "volume_up" else "volume_down"
    override val description = if (up) "音量を1段階上げる" else "音量を1段階下げる"
    override val remote = true
    override val parametersSchema: JsonObject = emptySchema

    override suspend fun execute(args: JsonObject): ToolResult = levelResult(volume.step(up))
}

class GetDeviceStatusTool(
    private val status: DeviceStatusRepository,
    private val volume: VolumeRepository,
    private val now: () -> ZonedDateTime = { ZonedDateTime.now() },
) : AgentTool {
    override val name = "get_device_status"
    override val description = "電池残量、音量、現在時刻を返す"
    override val remote = true
    override val parametersSchema: JsonObject = emptySchema

    override suspend fun execute(args: JsonObject): ToolResult {
        val battery = status.battery()
        return ToolResult.Ok(
            buildJsonObject {
                battery.percent?.let { put("battery_percent", it) }
                put("charging", battery.charging)
                put("volume_percent", volume.getLevel())
                put("time", now().format(DateTimeFormatter.ISO_OFFSET_DATE_TIME))
            }
        )
    }
}

/** 他の THINKLET アプリを起動する。他のアプリが前面に出ると、会話が止まるので、他のデバイスからは呼べない。 */
class LaunchAppTool(private val launcher: AppLauncher) : AgentTool {
    override val name = "launch_app"
    override val description =
        "THINKLETのアプリを起動する。proximitychecker は近接センサーのアプリ、soundcompass は音の方向のアプリ、camerarecorder はカメラ録画のアプリ"
    override val remote = false
    // 許可リストは設定で変わる(接続し直すたびに、hello で宣言し直す)ので、毎回作る
    override val parametersSchema: JsonObject
        get() = buildJsonObject {
            put("type", "object")
            put(
                "properties",
                buildJsonObject {
                    put(
                        "app",
                        buildJsonObject {
                            put("type", "string")
                            // 空の enum は、Gemini が拒否しかねない。空のときは付けず、実行で拒否する
                            if (launcher.allowedApps.isNotEmpty()) {
                                put(
                                    "enum",
                                    buildJsonArray {
                                        launcher.allowedApps.forEach { add(JsonPrimitive(it)) }
                                    },
                                )
                            }
                        },
                    )
                },
            )
            put("required", buildJsonArray { add(JsonPrimitive("app")) })
        }

    override suspend fun execute(args: JsonObject): ToolResult {
        val app =
            (args["app"] as? JsonPrimitive)?.takeIf { it.isString }?.content
                ?: return ToolResult.Error("app is required")
        if (app !in launcher.allowedApps)
            return ToolResult.Error(
                "app not allowed: $app (allowed: ${launcher.allowedApps.joinToString()})"
            )
        return if (launcher.launch(app)) {
            ToolResult.Ok(buildJsonObject { put("launched", app) })
        } else {
            ToolResult.Error("could not launch $app")
        }
    }
}
