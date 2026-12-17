package ai.fd.thinklet.app.agent.data.tts

import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class VoicePhrasesTest {
    @Test
    fun `すべての音声案内に、文言がある(短い日本語)`() {
        for (phrase in VoicePhrase.entries) {
            val text = VoicePhrases.textOf(phrase)
            assertTrue("$phrase", text.isNotBlank())
            assertTrue("$phrase は長すぎる: $text", text.length <= 30)
        }
    }

    @Test
    fun `設計書の文言`() {
        assertEquals("サーバーに接続できません", VoicePhrases.textOf(VoicePhrase.ConnectFailed))
        assertEquals("認証に失敗しました。設定を確認してください", VoicePhrases.textOf(VoicePhrase.AuthFailed))
        assertEquals("通信が切れました", VoicePhrases.textOf(VoicePhrase.Disconnected))
        assertEquals("接続しました", VoicePhrases.textOf(VoicePhrase.Reconnected))
        assertEquals("ほかの端末が使用中です", VoicePhrases.textOf(VoicePhrase.Busy))
    }
}
