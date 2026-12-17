package ai.fd.thinklet.app.agent.data.audio

import android.media.AudioManager

/** 会話中は、通話モード(`MODE_IN_COMMUNICATION`)にして、スピーカーで鳴らす(AEC を効かせる設定)。 会話が終わったら、元のモードに戻す。 */
class AndroidAudioSession(private val audioManager: AudioManager) : AudioSessionControl {
    private var previousMode = AudioManager.MODE_NORMAL
    private var previousSpeakerphone = false
    private var entered = false

    @Synchronized
    override fun enter() {
        if (entered) return
        previousMode = audioManager.mode
        previousSpeakerphone = audioManager.isSpeakerphoneOn
        audioManager.mode = AudioManager.MODE_IN_COMMUNICATION
        audioManager.isSpeakerphoneOn = true
        entered = true
    }

    @Synchronized
    override fun exit() {
        if (!entered) return
        audioManager.isSpeakerphoneOn = previousSpeakerphone
        audioManager.mode = previousMode
        entered = false
    }
}
