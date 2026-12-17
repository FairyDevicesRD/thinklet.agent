package ai.fd.thinklet.app.agent.domain.tool

import ai.fd.thinklet.app.agent.domain.repository.AppLauncher
import ai.fd.thinklet.app.agent.domain.repository.BatteryInfo
import ai.fd.thinklet.app.agent.domain.repository.DeviceStatusRepository
import ai.fd.thinklet.app.agent.domain.repository.VolumeRepository
import java.time.ZoneOffset
import java.time.ZonedDateTime
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeVolume(private var current: Int = 40) : VolumeRepository {
    var lastSet: Int? = null

    override fun getLevel(): Int = current

    override fun setLevel(percent: Int): Int {
        lastSet = percent
        current = (percent / 20) * 20
        return current
    }

    override fun step(up: Boolean): Int {
        current = (current + if (up) 20 else -20).coerceIn(20, 100)
        return current
    }
}

private class FakeStatus(
    private val info: BatteryInfo = BatteryInfo(percent = 80, charging = true)
) : DeviceStatusRepository {
    override fun battery() = info
}

private class FakeLauncher : AppLauncher {
    override var allowedApps = listOf("soundcompass", "camerarecorder")
    val launched = mutableListOf<String>()
    var succeed = true

    override fun launch(app: String): Boolean {
        launched += app
        return succeed
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class ToolsTest {
    private val volume = FakeVolume()
    private val launcher = FakeLauncher()
    private val now = ZonedDateTime.of(2026, 10, 27, 17, 30, 0, 0, ZoneOffset.ofHours(9))

    private fun args(vararg pairs: Pair<String, Int>): JsonObject = buildJsonObject {
        pairs.forEach { (k, v) -> put(k, v) }
    }

    private fun ok(result: ToolResult): JsonObject = (result as ToolResult.Ok).result

    // ---- 音量 ----

    @Test
    fun `set_volume は設定した値(実際の値)を返す`() = runTest {
        val result = ok(SetVolumeTool(volume).execute(args("level" to 60)))
        assertEquals(60, volume.lastSet)
        assertEquals(60, result["level"]!!.jsonPrimitive.int)
    }

    @Test
    fun `set_volume の範囲外や型違い、引数なしは、エラー`() = runTest {
        val tool = SetVolumeTool(volume)
        assertTrue(tool.execute(args("level" to -1)) is ToolResult.Error)
        assertTrue(tool.execute(args("level" to 101)) is ToolResult.Error)
        assertTrue(tool.execute(JsonObject(emptyMap())) is ToolResult.Error)
        assertTrue(tool.execute(buildJsonObject { put("level", "loud") }) is ToolResult.Error)
        assertEquals(null, volume.lastSet)
    }

    @Test
    fun `set_volume は、整数値の小数も受け付け、小数・null・真偽値・巨大な数は拒否する`() = runTest {
        val tool = SetVolumeTool(volume)
        assertTrue(
            tool.execute(buildJsonObject { put("level", JsonPrimitive(30.0)) }) is ToolResult.Ok
        )
        assertEquals(30, volume.lastSet)
        for (bad in
            listOf<kotlinx.serialization.json.JsonElement>(
                JsonPrimitive(30.5),
                kotlinx.serialization.json.JsonNull,
                JsonPrimitive(true),
                JsonPrimitive(2147483648L),
                JsonPrimitive(Double.NaN),
            )) {
            assertTrue(
                "$bad",
                tool.execute(buildJsonObject { put("level", bad) }) is ToolResult.Error,
            )
        }
    }

    @Test
    fun `set_volume の 0 と 100 は、受け付ける`() = runTest {
        assertTrue(SetVolumeTool(volume).execute(args("level" to 0)) is ToolResult.Ok)
        assertTrue(SetVolumeTool(volume).execute(args("level" to 100)) is ToolResult.Ok)
    }

    @Test
    fun `volume_up と volume_down は、1段階変えて、新しい値を返す`() = runTest {
        assertEquals(
            60,
            ok(VolumeStepTool(volume, up = true).execute(JsonObject(emptyMap())))["level"]!!
                .jsonPrimitive
                .int,
        )
        assertEquals(
            40,
            ok(VolumeStepTool(volume, up = false).execute(JsonObject(emptyMap())))["level"]!!
                .jsonPrimitive
                .int,
        )
    }

    @Test
    fun `音量ツールの名前と remote`() {
        assertEquals("set_volume", SetVolumeTool(volume).name)
        assertEquals("volume_up", VolumeStepTool(volume, up = true).name)
        assertEquals("volume_down", VolumeStepTool(volume, up = false).name)
        assertTrue(SetVolumeTool(volume).remote)
        assertTrue(VolumeStepTool(volume, up = true).remote)
    }

    // ---- 端末の状態 ----

    @Test
    fun `get_device_status は、電池・音量・時刻を返す`() = runTest {
        val result =
            ok(GetDeviceStatusTool(FakeStatus(), volume) { now }.execute(JsonObject(emptyMap())))
        assertEquals(80, result["battery_percent"]!!.jsonPrimitive.int)
        assertEquals(true, result["charging"]!!.jsonPrimitive.content.toBoolean())
        assertEquals(40, result["volume_percent"]!!.jsonPrimitive.int)
        assertEquals("2026-10-27T17:30:00+09:00", result["time"]!!.jsonPrimitive.content)
    }

    @Test
    fun `get_device_status は、電池残量が分からないとき、battery_percent を含めない`() = runTest {
        val unknown = FakeStatus(BatteryInfo(percent = null, charging = false))
        val result =
            ok(GetDeviceStatusTool(unknown, volume) { now }.execute(JsonObject(emptyMap())))
        assertEquals(false, result.containsKey("battery_percent"))
        assertEquals(40, result["volume_percent"]!!.jsonPrimitive.int)
    }

    // ---- アプリ起動 ----

    @Test
    fun `launch_app は、許可リストのアプリだけ起動する`() = runTest {
        val tool = LaunchAppTool(launcher)
        assertTrue(tool.execute(buildJsonObject { put("app", "soundcompass") }) is ToolResult.Ok)
        assertEquals(listOf("soundcompass"), launcher.launched)
        val denied = tool.execute(buildJsonObject { put("app", "settings") })
        assertTrue(denied is ToolResult.Error)
        assertEquals(listOf("soundcompass"), launcher.launched)
    }

    @Test
    fun `launch_app の失敗と、app の欠落は、エラー`() = runTest {
        val tool = LaunchAppTool(launcher)
        launcher.succeed = false
        assertTrue(
            tool.execute(buildJsonObject { put("app", "camerarecorder") }) is ToolResult.Error
        )
        assertTrue(tool.execute(JsonObject(emptyMap())) is ToolResult.Error)
    }

    @Test
    fun `launch_app は remote ではなく、スキーマに許可リストの enum を持つ`() {
        val tool = LaunchAppTool(launcher)
        assertEquals(false, tool.remote)
        assertTrue(tool.parametersSchema.toString().contains("soundcompass"))
    }

    @Test
    fun `launch_app の許可リストは、設定で変わると、スキーマにも実行にも反映される`() = runTest {
        val tool = LaunchAppTool(launcher)
        launcher.allowedApps = listOf("proximitychecker")
        val schema = tool.parametersSchema.toString()
        assertTrue(schema.contains("proximitychecker"))
        assertFalse(schema.contains("camerarecorder"))
        assertTrue(tool.execute(buildJsonObject { put("app", "soundcompass") }) is ToolResult.Error)
        assertTrue(
            tool.execute(buildJsonObject { put("app", "proximitychecker") }) is ToolResult.Ok
        )
    }

    @Test
    fun `launch_app の許可リストが空なら、スキーマに空の enum を出さない`() {
        launcher.allowedApps = emptyList()
        assertFalse(LaunchAppTool(launcher).parametersSchema.toString().contains("enum"))
    }

    @Test
    fun `launch_app の説明に、近接センサーのアプリの呼び方がある`() {
        assertTrue(LaunchAppTool(launcher).description.contains("近接センサー"))
    }

    // ---- ToolRegistry ----

    private class EchoTool(override val name: String = "echo") : AgentTool {
        override val description = "echo"
        override val remote = true
        override val parametersSchema = buildJsonObject { put("type", "object") }

        override suspend fun execute(args: JsonObject): ToolResult = ToolResult.Ok(args)
    }

    @Test
    fun `登録したツールを、名前で実行できる`() = runTest {
        val registry = ToolRegistry(listOf(EchoTool()))
        val result = registry.execute("echo", buildJsonObject { put("a", 1) }, timeoutMs = 1000)
        assertEquals(1, ok(result)["a"]!!.jsonPrimitive.int)
    }

    @Test
    fun `知らないツール名は、エラー`() = runTest {
        val result = ToolRegistry(listOf(EchoTool())).execute("nope", JsonObject(emptyMap()), 1000)
        assertEquals(ToolResult.Error("unknown tool: nope"), result)
    }

    @Test
    fun `ツールが例外を投げても、エラーに変換する`() = runTest {
        val broken =
            object : AgentTool by EchoTool("broken") {
                override suspend fun execute(args: JsonObject): ToolResult =
                    throw IllegalStateException("camera busy")
            }
        val result = ToolRegistry(listOf(broken)).execute("broken", JsonObject(emptyMap()), 1000)
        assertEquals(ToolResult.Error("camera busy"), result)
    }

    @Test
    fun `時間内に終わらなければ、タイムアウトのエラー`() = runTest {
        val slow =
            object : AgentTool by EchoTool("slow") {
                override suspend fun execute(args: JsonObject): ToolResult {
                    delay(10_000)
                    return ToolResult.Ok(JsonObject(emptyMap()))
                }
            }
        val registry = ToolRegistry(listOf(slow))
        var result: ToolResult? = null
        val job = launch {
            result = registry.execute("slow", JsonObject(emptyMap()), timeoutMs = 2000)
        }
        advanceTimeBy(2001)
        job.join()
        assertEquals(ToolResult.Error("timeout after 2000ms"), result)
    }

    @Test
    fun `他のデバイスからの呼び出しは、remote が false のツールを実行しない`() = runTest {
        val local =
            object : AgentTool by EchoTool("local_only") {
                override val remote = false
            }
        val registry = ToolRegistry(listOf(local, EchoTool("shared")))
        val args = JsonObject(emptyMap())
        assertEquals(
            ToolResult.Error("not callable from another device: local_only"),
            registry.execute("local_only", args, 1000, fromRemote = true),
        )
        assertTrue(registry.execute("local_only", args, 1000, fromRemote = false) is ToolResult.Ok)
        assertTrue(registry.execute("shared", args, 1000, fromRemote = true) is ToolResult.Ok)
    }

    @Test
    fun `find は、名前でツールを引く(無ければ null)`() {
        val registry = ToolRegistry(listOf(EchoTool("a"), EchoTool("b")))
        assertEquals("b", registry.find("b")!!.name)
        assertEquals(null, registry.find("c"))
    }

    @Test
    fun `名前が重複するツールは登録できない`() {
        try {
            ToolRegistry(listOf(EchoTool(), EchoTool()))
            org.junit.Assert.fail()
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message!!.contains("echo"))
        }
    }

    @Test
    fun `ツールの定義の一覧を返す`() {
        val registry = ToolRegistry(listOf(SetVolumeTool(volume), LaunchAppTool(launcher)))
        assertEquals(listOf("set_volume", "launch_app"), registry.tools.map { it.name })
    }
}
