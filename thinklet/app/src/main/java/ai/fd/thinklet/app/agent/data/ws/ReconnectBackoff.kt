package ai.fd.thinklet.app.agent.data.ws

/** 再接続の待ち時間。指数バックオフ(1s → 最大10s。`protocol/01-protocol.md` §1)。 */
class ReconnectBackoff(private val initialMs: Long = INITIAL_MS, private val maxMs: Long = MAX_MS) {
    private var nextMs = initialMs

    fun nextDelayMs(): Long {
        val delay = nextMs
        nextMs = minOf(nextMs * 2, maxMs)
        return delay
    }

    fun reset() {
        nextMs = initialMs
    }

    companion object {
        const val INITIAL_MS = 1_000L
        const val MAX_MS = 10_000L
    }
}
