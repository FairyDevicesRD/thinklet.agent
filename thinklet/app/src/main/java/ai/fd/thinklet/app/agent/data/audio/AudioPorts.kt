package ai.fd.thinklet.app.agent.data.audio

/** マイクの取り込み(`AudioRecord`)。会話中だけ動かす。 */
interface MicSource {
    /**
     * 取り込みを始めて、40ms ごとの PCM16(16kHz / mono)を `onFrame` に渡す。始められなければ false。
     * 取り込みの途中で読み取りが止まったら、`onError` を呼ぶ。
     */
    fun start(onFrame: (ByteArray) -> Unit, onError: () -> Unit): Boolean

    fun stop()
}

/** 取り込んだ時刻つきの `MicSource`。録画が、映像と音声を、同じ時計(`CLOCK_BOOTTIME`)で合わせるために使う。 */
interface TimedMicSource : MicSource {
    /** `onFrame` の 2 つ目は、そのフレームの最初のサンプルを取り込んだ時刻(`CLOCK_BOOTTIME`、マイクロ秒)。 */
    fun startTimed(
        onFrame: (pcm: ByteArray, captureTimeUs: Long) -> Unit,
        onError: () -> Unit,
    ): Boolean
}

/** エージェントの発話の再生(`AudioTrack`、24kHz / mono / PCM16)。 */
interface AudioPlayback {
    fun write(pcm: ByteArray)

    /** 再生キューを即座に破棄する(割り込み、`audio.flush`)。 */
    fun flush()

    fun release()
}

/** 会話中のオーディオの状態(`MODE_IN_COMMUNICATION`)。録音と再生を、同じ通話モードに合わせる。 */
interface AudioSessionControl {
    fun enter()

    fun exit()
}

/** 録画のための、マイクの分け取り(`SharedMicSource`)。会話が動いているかどうかに関わらず、録画のあいだだけ PCM を受ける。 */
interface RecordingMic {
    /**
     * PCM16(16kHz / mono)を、40ms ごとに、取り込んだ時刻(`CLOCK_BOOTTIME`、マイクロ秒)つきで `onFrame` に渡す。始められなければ
     * false。
     */
    fun startTap(
        onFrame: (pcm: ByteArray, captureTimeUs: Long) -> Unit,
        onError: () -> Unit,
    ): Boolean

    fun stopTap()
}
