package ai.fd.thinklet.app.agent.domain.demo

import ai.fd.thinklet.app.agent.domain.model.ConversationState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DemoStateTest {
    private val empty = DemoState()

    // ---- 字幕 ----

    @Test
    fun `字幕は、受信するたびに、表示を丸ごと置き換える(text は累積した全文)`() {
        val s1 = empty.withTranscript(turnId = 1, role = SpeakerRole.User, text = "音量を")
        val s2 = s1.withTranscript(turnId = 1, role = SpeakerRole.User, text = "音量を下げて")
        assertEquals("音量を下げて", s2.userText)
    }

    @Test
    fun `ユーザーとエージェントの両方を、別々に表示する`() {
        val state =
            empty
                .withTranscript(1, SpeakerRole.User, "こんにちは")
                .withTranscript(1, SpeakerRole.Agent, "はい、こんにちは")
        assertEquals("こんにちは", state.userText)
        assertEquals("はい、こんにちは", state.agentText)
    }

    @Test
    fun `新しい turn_id が来たら、前のターンの表示を消して切り替える`() {
        val state =
            empty
                .withTranscript(1, SpeakerRole.User, "音量を下げて")
                .withTranscript(1, SpeakerRole.Agent, "下げました")
                .withTranscript(2, SpeakerRole.User, "ありがとう")
        assertEquals("ありがとう", state.userText)
        assertEquals("前のターンのエージェントの表示は消える", "", state.agentText)
        assertEquals(2, state.turnId)
    }

    @Test
    fun `古い turn_id の字幕が遅れて届いても、いまの表示を壊さない`() {
        val state =
            empty
                .withTranscript(2, SpeakerRole.User, "新しい発話")
                .withTranscript(1, SpeakerRole.Agent, "古い応答")
        assertEquals("新しい発話", state.userText)
        assertEquals("", state.agentText)
    }

    @Test
    fun `新しい会話を始めたら、字幕を消す`() {
        val state =
            empty
                .withTranscript(1, SpeakerRole.User, "x")
                .withTranscript(1, SpeakerRole.Agent, "y")
                .forNewConversation()
        assertEquals("", state.userText)
        assertEquals("", state.agentText)
        assertEquals(0, state.turnId)
    }

    // ---- ツールログ ----

    @Test
    fun `ツールログは、新しいものを先頭に、最近の数件だけ残す`() {
        var state = empty
        for (i in 1..(DemoState.MAX_TOOL_LOG + 3)) state =
            state.withToolLog(ToolLogEntry("ログ$i", ok = true))
        assertEquals(DemoState.MAX_TOOL_LOG, state.toolLog.size)
        assertEquals("ログ${DemoState.MAX_TOOL_LOG + 3}", state.toolLog.first().text)
    }

    // ---- 送信フレーム ----

    @Test
    fun `送信したフレームを、最新の1枚だけ持つ(更新のたびに、新しい世代になる)`() {
        val s1 = empty.withFrame(byteArrayOf(1))
        val s2 = s1.withFrame(byteArrayOf(2))
        assertEquals(listOf<Byte>(2), s2.frame!!.bytes.toList())
        assertTrue(s2.frame!!.sequence > s1.frame!!.sequence)
    }

    @Test
    fun `カメラが動いていないとき(待機中)は、フレームを表示しない`() {
        val state = empty.withFrame(byteArrayOf(1)).withoutFrame()
        assertNull(state.frame)
    }

    // ---- ツールログの文言 ----

    @Test
    fun `自分の会話で実行したツールは、結果を日本語で表示する`() {
        assertEquals(
            "音量を40%にしました",
            ToolLogFormatter.format("set_volume", origin = null, ok = true, level = 40).text,
        )
        assertEquals(
            "音量を60%に上げました",
            ToolLogFormatter.format("volume_up", null, true, level = 60).text,
        )
        assertEquals(
            "音量を20%に下げました",
            ToolLogFormatter.format("volume_down", null, true, level = 20).text,
        )
        assertEquals("録画を始めました", ToolLogFormatter.format("start_recording", null, true).text)
        assertEquals("録画を止めました", ToolLogFormatter.format("stop_recording", null, true).text)
        assertEquals("写真を撮りました", ToolLogFormatter.format("take_photo", null, true).text)
        assertEquals("撮影して、AIに見せました", ToolLogFormatter.format("take_snapshot", null, true).text)
        assertEquals("端末の状態を調べました", ToolLogFormatter.format("get_device_status", null, true).text)
        assertEquals(
            "soundcompass を起動しました",
            ToolLogFormatter.format("launch_app", null, true, detail = "soundcompass").text,
        )
    }

    @Test
    fun `他のデバイスから呼ばれたものは、呼び出し元の呼び名を付ける`() {
        assertEquals(
            "アトムから録画開始を受けました",
            ToolLogFormatter.format("start_recording", origin = "アトム", ok = true).text,
        )
        assertEquals("アトムから録画停止を受けました", ToolLogFormatter.format("stop_recording", "アトム", true).text)
        assertEquals("アトムから写真撮影を受けました", ToolLogFormatter.format("take_photo", "アトム", true).text)
        assertEquals(
            "アトムから音量の変更を受けました",
            ToolLogFormatter.format("set_volume", "アトム", true, level = 30).text,
        )
        assertEquals(
            "アトムから音量の変更を受けました",
            ToolLogFormatter.format("volume_down", "アトム", true, level = 30).text,
        )
    }

    @Test
    fun `呼び名が無い他のデバイスは、デバイスIDで表す`() {
        assertEquals(
            "esp32-001から録画開始を受けました",
            ToolLogFormatter.format("start_recording", origin = "esp32-001", ok = true).text,
        )
    }

    @Test
    fun `失敗は、失敗したと分かる文言にする`() {
        val entry =
            ToolLogFormatter.format(
                "start_recording",
                null,
                ok = false,
                detail = "already recording",
            )
        assertFalse(entry.ok)
        assertEquals("録画を始められませんでした(already recording)", entry.text)
    }

    @Test
    fun `知らないツールも、名前で表示する`() {
        assertEquals("foo を実行しました", ToolLogFormatter.format("foo", null, true).text)
    }

    // ---- 長い字幕は、最新の部分(末尾)を見せる ----

    @Test
    fun `短い字幕は、そのまま`() {
        assertEquals("音量を下げて", DemoText.tail("音量を下げて", maxChars = 30))
    }

    @Test
    fun `長い字幕は、省略記号をつけて、最新の末尾を見せる(累積した全文の先頭ではなく)`() {
        val long = "あ".repeat(20) + "い".repeat(20)
        val shown = DemoText.tail(long, maxChars = 10)
        assertEquals("…" + "い".repeat(9), shown)
        assertEquals(10, shown.length)
    }

    @Test
    fun `ちょうど上限の長さなら、省略しない`() {
        assertEquals("a".repeat(10), DemoText.tail("a".repeat(10), maxChars = 10))
    }

    @Test
    fun `空の字幕は空`() {
        assertEquals("", DemoText.tail("", maxChars = 10))
    }

    // ---- 状態の表示 ----

    @Test
    fun `すべての状態に、観客に読める表示名がある`() {
        val labels = ConversationState.entries.associateWith { DemoStatus.of(it).label }
        assertEquals("待機中", labels[ConversationState.Standby])
        assertEquals("聞いています", labels[ConversationState.Listening])
        assertEquals("考え中", labels[ConversationState.Thinking])
        assertEquals("話しています", labels[ConversationState.Speaking])
        assertEquals("開始しています", labels[ConversationState.Connecting])
        assertEquals("未接続", labels[ConversationState.Disconnected])
        assertEquals("表示名は、状態ごとに違う", labels.values.toSet().size, labels.size)
    }

    @Test
    fun `色の意味(トーン)は、状態ごとに、会話の流れで区別できる`() {
        assertEquals(DemoStatus.Tone.Error, DemoStatus.of(ConversationState.Disconnected).tone)
        assertEquals(DemoStatus.Tone.Idle, DemoStatus.of(ConversationState.Standby).tone)
        assertEquals(DemoStatus.Tone.Listening, DemoStatus.of(ConversationState.Listening).tone)
        assertEquals(DemoStatus.Tone.Thinking, DemoStatus.of(ConversationState.Thinking).tone)
        assertEquals(DemoStatus.Tone.Speaking, DemoStatus.of(ConversationState.Speaking).tone)
        assertEquals(DemoStatus.Tone.Pending, DemoStatus.of(ConversationState.Connecting).tone)
    }

    // ---- 設定の要約 ----

    @Test
    fun `トークンはマスクして表示する`() {
        assertEquals("••••••••", ConfigSummary.maskToken("change-me"))
        assertEquals("(未設定)", ConfigSummary.maskToken(""))
    }

    @Test
    fun `設定の要約に、トークンの中身が含まれない`() {
        val summary = ConfigSummary("ws://host:8081/v1/ws", "thinklet-001", "secret-token-123")
        assertFalse(summary.toString().contains("secret-token-123"))
        assertEquals("thinklet-001", summary.deviceId)
        assertTrue(summary.tokenMasked.all { it == '•' })
    }
}
