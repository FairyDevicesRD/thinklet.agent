package ai.fd.thinklet.app.agent.data.tts

import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase

/** 音声案内の文言。多言語化の余地のため、ここにまとめる。 */
object VoicePhrases {
    fun textOf(phrase: VoicePhrase): String =
        when (phrase) {
            VoicePhrase.ConnectFailed -> "サーバーに接続できません"
            VoicePhrase.AuthFailed -> "認証に失敗しました。設定を確認してください"
            VoicePhrase.Disconnected -> "通信が切れました"
            VoicePhrase.Reconnected -> "接続しました"
            VoicePhrase.Busy -> "ほかの端末が使用中です"
        }
}
