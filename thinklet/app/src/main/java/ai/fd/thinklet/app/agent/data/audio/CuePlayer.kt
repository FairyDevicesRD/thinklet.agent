package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import android.util.Log

/** 装着者への通知音。 */
interface CuePlayer {
    fun play(cue: Cue)

    /** 鳴り終わるまで待つ(上限つき)。カメラを動かす前に、装着者へ確実に知らせるために使う。 */
    suspend fun playAndAwait(cue: Cue) = play(cue)
}

class LogCuePlayer : CuePlayer {
    override fun play(cue: Cue) {
        Log.i("AgentCue", "cue=$cue")
    }
}
