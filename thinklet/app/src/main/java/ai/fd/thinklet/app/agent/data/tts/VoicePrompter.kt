package ai.fd.thinklet.app.agent.data.tts

import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase

/** ローカルTTS(Josee TTS)による音声案内。使えないとき(未導入、初期化の失敗)は、何もしない(効果音だけになる)。 */
interface VoicePrompter {
    fun speak(phrase: VoicePhrase)

    /** 話している途中や、順番待ちの案内を止める(会話を始めるとき。エージェントの声やマイクと重ならないように)。 */
    fun stop()
}
