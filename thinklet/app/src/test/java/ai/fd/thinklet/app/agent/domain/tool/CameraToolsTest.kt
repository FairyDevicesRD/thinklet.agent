package ai.fd.thinklet.app.agent.domain.tool

import ai.fd.thinklet.app.agent.domain.repository.CameraGateway
import ai.fd.thinklet.app.agent.domain.repository.RecordingResult
import ai.fd.thinklet.app.agent.domain.repository.RecordingStart
import ai.fd.thinklet.app.agent.domain.repository.SavedFile
import ai.fd.thinklet.app.agent.domain.repository.SnapshotSender
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeCamera : CameraGateway {
    val events = mutableListOf<String>()
    var snapshot: ByteArray? = byteArrayOf(1, 2, 3)
    var failWith: Exception? = null

    override suspend fun takeSnapshot(): ByteArray {
        events += "snapshot"
        failWith?.let { throw it }
        return snapshot ?: throw IllegalStateException("no image")
    }

    override suspend fun takePhoto(): SavedFile {
        events += "photo"
        failWith?.let { throw it }
        return SavedFile("/files/photo_1.jpg", 5_000)
    }

    var recordingAudio = true

    override suspend fun startRecording(): RecordingStart {
        events += "start"
        failWith?.let { throw it }
        return RecordingStart("/files/rec_1.mp4", audio = recordingAudio)
    }

    override suspend fun stopRecording(): RecordingResult {
        events += "stop"
        failWith?.let { throw it }
        return RecordingResult(
            "/files/rec_1.mp4",
            durationMs = 4_200,
            bytes = 1_000_000,
            audio = recordingAudio,
        )
    }
}

private class FakeSender(var connected: Boolean = true) : SnapshotSender {
    val sent = mutableListOf<ByteArray>()
    val order: MutableList<String>? = null

    override fun sendSnapshot(jpeg: ByteArray): Boolean {
        if (!connected) return false
        sent += jpeg
        return true
    }
}

class CameraToolsTest {
    private val camera = FakeCamera()
    private val sender = FakeSender()
    private val noArgs = JsonObject(emptyMap())

    @Test
    fun `take_snapshot は、撮影した JPEG を 0x04 で送ってから、成功を返す`() = runTest {
        val result = TakeSnapshotTool(camera, sender).execute(noArgs) as ToolResult.Ok
        assertEquals(1, sender.sent.size)
        assertEquals(listOf<Byte>(1, 2, 3), sender.sent[0].toList())
        assertEquals(3, result.result["bytes"]!!.jsonPrimitive.int)
    }

    @Test
    fun `take_snapshot は、送れなかった(未接続)ら、エラーを返す`() = runTest {
        val result = TakeSnapshotTool(camera, FakeSender(connected = false)).execute(noArgs)
        assertTrue(result is ToolResult.Error)
    }

    @Test
    fun `take_snapshot は、撮影に失敗したら、画像を送らずにエラーを返す`() = runTest {
        camera.failWith = IllegalStateException("camera busy")
        val localSender = FakeSender()
        val result = runCatching { TakeSnapshotTool(camera, localSender).execute(noArgs) }
        // 例外は ToolRegistry がエラーに変換する。ここでは、画像が送られていないことを確認する
        assertEquals(0, localSender.sent.size)
        assertTrue(result.isFailure || result.getOrNull() is ToolResult.Error)
    }

    @Test
    fun `take_snapshot は他のデバイスから呼べず、take_photo と録画は呼べる`() {
        assertFalse(TakeSnapshotTool(camera, sender).remote)
        assertTrue(TakePhotoTool(camera).remote)
        assertTrue(StartRecordingTool(camera).remote)
        assertTrue(StopRecordingTool(camera).remote)
    }

    @Test
    fun `撮影と録画のツールは、カメラを使うと申告し、それ以外は申告しない`() {
        assertTrue(TakePhotoTool(camera).usesCamera)
        assertTrue(StartRecordingTool(camera).usesCamera)
        assertTrue(StopRecordingTool(camera).usesCamera)
        // take_snapshot は、会話中の映像と一体(自分の会話のみ)なので、他のデバイスへの通知の対象ではない
        assertFalse(TakeSnapshotTool(camera, sender).usesCamera)
    }

    @Test
    fun `take_photo は、保存したファイルの場所を返す`() = runTest {
        val result = TakePhotoTool(camera).execute(noArgs) as ToolResult.Ok
        assertEquals("/files/photo_1.jpg", result.result["path"]!!.jsonPrimitive.content)
        assertEquals(5_000, result.result["bytes"]!!.jsonPrimitive.int)
    }

    @Test
    fun `録画の開始と停止`() = runTest {
        val started = StartRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertTrue(started.result["recording"]!!.jsonPrimitive.boolean)
        assertEquals("/files/rec_1.mp4", started.result["path"]!!.jsonPrimitive.content)
        val stopped = StopRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertFalse(stopped.result["recording"]!!.jsonPrimitive.boolean)
        assertEquals(4, stopped.result["duration_sec"]!!.jsonPrimitive.int)
        assertEquals(listOf("start", "stop"), camera.events)
    }

    @Test
    fun `録画の開始と停止の応答に、音声の有無(audio)を含める`() = runTest {
        val started = StartRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertTrue(started.result["audio"]!!.jsonPrimitive.boolean)
        val stopped = StopRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertTrue(stopped.result["audio"]!!.jsonPrimitive.boolean)
        camera.recordingAudio = false
        val startedWithout = StartRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertFalse(startedWithout.result["audio"]!!.jsonPrimitive.boolean)
        val stoppedWithout = StopRecordingTool(camera).execute(noArgs) as ToolResult.Ok
        assertFalse(stoppedWithout.result["audio"]!!.jsonPrimitive.boolean)
    }

    @Test
    fun `ゲートウェイの失敗(すでに録画中など)は、ToolRegistry がエラーに変換する`() = runTest {
        camera.failWith = IllegalStateException("already recording")
        val registry = ToolRegistry(listOf(StartRecordingTool(camera)))
        val result = registry.execute("start_recording", noArgs, timeoutMs = 1000)
        assertEquals(ToolResult.Error("already recording"), result)
    }

    @Test
    fun `ツールの名前と、引数のスキーマ(引数なし)`() {
        val tools =
            listOf(
                TakeSnapshotTool(camera, sender),
                TakePhotoTool(camera),
                StartRecordingTool(camera),
                StopRecordingTool(camera),
            )
        assertEquals(
            listOf("take_snapshot", "take_photo", "start_recording", "stop_recording"),
            tools.map { it.name },
        )
        for (tool in tools) {
            assertTrue(tool.description.length <= 40)
            assertEquals("object", tool.parametersSchema["type"]!!.jsonPrimitive.content)
        }
    }
}
