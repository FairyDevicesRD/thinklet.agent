package ai.fd.thinklet.app.agent.data.tts

import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase
import android.content.Context
import android.media.AudioAttributes
import android.speech.tts.TextToSpeech
import android.util.Log
import java.util.Locale

/**
 * Josee TTS(オフラインの日本語・英語の TextToSpeech エンジン。`ai.fd.josee.app.tts`)で、音声案内を話す。
 * システムの既定のエンジンは変えず、パッケージ名を指定して使う。初期化は、サービスの開始時に1回行う
 * (初回は約2秒かかるので、最初の音声案内で、待たせない)。エンジンが無い・初期化に失敗したときは、何もしない。 声はエージェントの声と同じ通話の系統で鳴る。
 */
class JoseeVoicePrompter(context: Context) : VoicePrompter {
    @Volatile private var ready = false

    /** 初期化の前に頼まれた、最後の案内。初期化が済んだら話す(起動直後の案内を、捨てない)。 */
    @Volatile private var pending: VoicePhrase? = null
    private val tts: TextToSpeech =
        TextToSpeech(context.applicationContext, { status -> onInit(status) }, ENGINE)

    private fun onInit(status: Int) {
        if (status != TextToSpeech.SUCCESS) {
            Log.w(
                TAG,
                "Josee TTS is not available (status=$status). Voice guidance is disabled; cues only.",
            )
            return
        }
        val language = tts.setLanguage(Locale.JAPANESE)
        if (
            language == TextToSpeech.LANG_MISSING_DATA ||
                language == TextToSpeech.LANG_NOT_SUPPORTED
        ) {
            Log.w(
                TAG,
                "Japanese is not available in Josee TTS (result=$language). Voice guidance is disabled.",
            )
            return
        }
        tts.setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                .build()
        )
        ready = true
        Log.i(TAG, "Josee TTS ready")
        pending?.let {
            pending = null
            speak(it)
        }
    }

    override fun speak(phrase: VoicePhrase) {
        if (!ready) {
            // 初期化の完了を待つ(初回は約 2 秒)。失敗していたら、話されないだけ
            Log.w(TAG, "TTS not ready; will speak after initialization: $phrase")
            pending = phrase
            return
        }
        Log.i(TAG, "speak $phrase")
        tts.speak(VoicePhrases.textOf(phrase), TextToSpeech.QUEUE_ADD, null, "guidance-$phrase")
    }

    override fun stop() {
        pending = null
        if (ready) tts.stop()
    }

    private companion object {
        const val TAG = "AgentVoice"
        const val ENGINE = "ai.fd.josee.app.tts"
    }
}
