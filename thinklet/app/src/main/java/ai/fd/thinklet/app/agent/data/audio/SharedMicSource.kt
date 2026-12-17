package ai.fd.thinklet.app.agent.data.audio

/**
 * マイクの共有。`AudioRecord` は1本だけ動かし、会話(エージェントへ送る)と録画(ファイルに書く)の両方に PCM を配る。 2本目の `AudioRecord`
 * は開始に失敗し、CameraX の音声は無音になるので、1本を分け合う。 取り込みは、最初の利用者が始めたときに始まり、最後の利用者が止めたときに止まる。
 */
class SharedMicSource(private val inner: TimedMicSource) : MicSource, RecordingMic {
    /**
     * 利用者。解除したあとに、コールバックが走らないようにする: `deliver` と `deactivate` は同じモニターで排他する。 `deactivate`
     * は、実行中のコールバックが終わるまで戻らない(取り込みのスレッド自身から呼ばれても、固まらない)。
     */
    private class Consumer(val onFrame: (ByteArray, Long) -> Unit, val onError: () -> Unit) {
        private var active = true

        @Synchronized
        fun deliver(pcm: ByteArray, captureTimeUs: Long) {
            if (active) onFrame(pcm, captureTimeUs)
        }

        @Synchronized
        fun deactivate() {
            active = false
        }
    }

    private val lock = Any()
    @Volatile private var conversation: Consumer? = null
    @Volatile private var tap: Consumer? = null
    private var running = false
    private var failed = false // 読み取りが止まった(次の利用者が来たら、取り込みを作り直す)

    override fun start(onFrame: (ByteArray) -> Unit, onError: () -> Unit): Boolean =
        join({ pcm, _ -> onFrame(pcm) }, onError, { conversation }) { conversation = it }

    override fun stop() = leave({ conversation }) { conversation = null }

    override fun startTap(onFrame: (ByteArray, Long) -> Unit, onError: () -> Unit): Boolean =
        join(onFrame, onError, { tap }) { tap = it }

    override fun stopTap() = leave({ tap }) { tap = null }

    private fun join(
        onFrame: (ByteArray, Long) -> Unit,
        onError: () -> Unit,
        current: () -> Consumer?,
        register: (Consumer) -> Unit,
    ): Boolean {
        var replaced: Consumer? = null
        val ok =
            synchronized(lock) {
                if (failed) { // 前の取り込みは、読み取りが止まったまま。一度止めて、作り直す
                    inner.stop()
                    running = false
                    failed = false
                }
                if (!running) {
                    if (!inner.startTimed(::dispatch, ::dispatchError)) return@synchronized false
                    running = true
                }
                replaced = current()
                register(Consumer(onFrame, onError))
                true
            }
        replaced?.deactivate() // 置き換えられた利用者のコールバックが終わるのを、ロックの外で待つ
        return ok
    }

    private fun leave(current: () -> Consumer?, unregister: () -> Unit) {
        var left: Consumer? = null
        synchronized(lock) {
            left = current()
            unregister()
            if (running && conversation == null && tap == null) {
                running = false
                failed = false
                inner.stop()
            }
        }
        // 実行中のコールバックが終わってから戻る(戻ったあとに、解除した利用者へフレームを渡さない)。ロックの外で待つ
        left?.deactivate()
    }

    // 取り込みのスレッドから呼ばれる。ロックは取らない(利用者の登録と解除は、別のスレッドから来る)
    private fun dispatch(pcm: ByteArray, captureTimeUs: Long) {
        conversation?.deliver(pcm, captureTimeUs)
        tap?.deliver(pcm, captureTimeUs)
    }

    private fun dispatchError() {
        synchronized(lock) { failed = true }
        val consumers = listOfNotNull(conversation, tap)
        consumers.forEach { it.onError() }
    }
}
