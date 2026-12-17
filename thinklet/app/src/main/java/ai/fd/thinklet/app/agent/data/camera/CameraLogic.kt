package ai.fd.thinklet.app.agent.data.camera

import kotlin.math.roundToInt

data class Size2D(val width: Int, val height: Int)

object ImageSizing {
    /** 長辺が `maxEdge` 以下になるよう、縦横比を保って縮小した寸法。すでに収まっていれば、そのまま。 */
    fun fit(width: Int, height: Int, maxEdge: Int): Size2D {
        require(width > 0 && height > 0 && maxEdge > 0) {
            "invalid size: ${width}x$height max=$maxEdge"
        }
        val longEdge = maxOf(width, height)
        if (longEdge <= maxEdge) return Size2D(width, height)
        val scale = maxEdge.toDouble() / longEdge
        return Size2D(
            width = (width * scale).roundToInt().coerceAtLeast(1),
            height = (height * scale).roundToInt().coerceAtLeast(1),
        )
    }

    /**
     * 送る JPEG の長辺の上限。`hello.ack.video` の上限と `camera.max_edge` の小さい方(`protocol/01-protocol.md`
     * §3.2)。
     */
    fun limit(serverMaxEdge: Int, cameraMaxEdge: Int): Int = minOf(serverMaxEdge, cameraMaxEdge)
}

/** 解析のフレームを、指定した fps に間引く(`hello.ack.video.fps`)。 */
class FrameSampler(private val fps: Int) {
    private var lastSentMs: Long? = null

    fun shouldSend(nowMs: Long): Boolean {
        if (fps <= 0) return false
        val last = lastSentMs
        val intervalMs = 1000L / fps
        if (last != null && nowMs - last < intervalMs) return false
        lastSentMs = nowMs
        return true
    }

    fun reset() {
        lastSentMs = null
    }
}

/** カメラを使う理由。 */
enum class CameraReason {
    Stream,
    Recording,
    Photo,
}

/**
 * カメラの使用状況。どれか1つでも使っている間は、カメラ LED を点灯し、すべて止まったら消灯する。使用中かどうかが変わったときだけ、LED に伝える(サービスへの接続の負荷を減らす)。
 *
 * 同じ理由が重なる(並列の `take_snapshot` と `take_photo` など)ので、理由ごとに数える。 先に終わった方が、後の方のカメラを落とさない。`acquire` より多い
 * `release` は、無視する。
 */
class CameraUsage(private val onActiveChanged: (Boolean) -> Unit) {
    private val counts = mutableMapOf<CameraReason, Int>()

    val isActive: Boolean
        @Synchronized get() = counts.isNotEmpty()

    @Synchronized fun isUsedFor(reason: CameraReason): Boolean = reason in counts

    @Synchronized
    fun acquire(reason: CameraReason) {
        val wasActive = counts.isNotEmpty()
        counts[reason] = (counts[reason] ?: 0) + 1
        if (!wasActive) onActiveChanged(true)
    }

    @Synchronized
    fun release(reason: CameraReason) {
        val count = counts[reason] ?: return
        if (count > 1) counts[reason] = count - 1 else counts.remove(reason)
        if (counts.isEmpty()) onActiveChanged(false)
    }

    @Synchronized
    fun releaseAll() {
        if (counts.isEmpty()) return
        counts.clear()
        onActiveChanged(false)
    }
}
