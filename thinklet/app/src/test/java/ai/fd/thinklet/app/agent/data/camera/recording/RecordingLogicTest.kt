package ai.fd.thinklet.app.agent.data.camera.recording

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingLogicTest {
    // ---- 時刻の合わせ方 ----

    @Test
    fun `録画の 0 秒は、最初に書く映像のキーフレームの時刻`() {
        val timeline = RecordingTimeline()
        assertNull(timeline.videoTime(1_000_000L, keyFrame = false)) // キーフレームの前のフレームは、書かない
        assertEquals(0L, timeline.videoTime(1_040_000L, keyFrame = true))
        assertEquals(33_000L, timeline.videoTime(1_073_000L, keyFrame = false))
    }

    @Test
    fun `音声は、映像の 0 秒より前のサンプルを捨て、後は、同じ時計で合わせる`() {
        val timeline = RecordingTimeline()
        assertNull(timeline.audioTime(900_000L)) // 映像が始まる前(0 秒が決まっていない)
        timeline.videoTime(1_000_000L, keyFrame = true)
        assertNull(timeline.audioTime(990_000L))
        assertEquals(0L, timeline.audioTime(1_000_000L))
        assertEquals(64_000L, timeline.audioTime(1_064_000L))
    }

    @Test
    fun `トラックごとの時刻は、戻らない`() {
        val track = MonotonicTrack()
        assertEquals(100L, track.next(100L))
        assertEquals(200L, track.next(200L))
        assertEquals(200L, track.next(150L)) // 戻ったら、直前の時刻に揃える
        assertEquals(300L, track.next(300L))
    }

    // ---- 上限 ----

    @Test
    fun `録画の長さが上限を超えたら、超えたことを知らせる`() {
        val limits = RecordingLimits(maxDurationUs = 1_000_000L, maxBytes = 1_000_000L)
        assertFalse(limits.exceeded(timeUs = 500_000L, bytesSoFar = 10L))
        assertTrue(limits.exceeded(timeUs = 1_000_000L, bytesSoFar = 10L))
    }

    @Test
    fun `ファイルの大きさが上限を超えたら、超えたことを知らせる`() {
        val limits = RecordingLimits(maxDurationUs = 10_000_000L, maxBytes = 1_000L)
        assertFalse(limits.exceeded(timeUs = 1L, bytesSoFar = 999L))
        assertTrue(limits.exceeded(timeUs = 1L, bytesSoFar = 1_000L))
    }

    // ---- 書き始めの待ち合わせ ----

    @Test
    fun `両方のフォーマットが揃うまで、サンプルをためて、揃ったら、届いた順に書く`() {
        val written = mutableListOf<String>()
        val gate = MuxerGate<String> { written += it }
        gate.offer("v1")
        gate.offer("a1")
        gate.offer("v2")
        assertEquals(emptyList<String>(), written)
        gate.open()
        assertEquals(listOf("v1", "a1", "v2"), written)
        gate.offer("a2")
        assertEquals(listOf("v1", "a1", "v2", "a2"), written)
    }

    @Test
    fun `閉じたあとのサンプルは、捨てる`() {
        val written = mutableListOf<String>()
        val gate = MuxerGate<String> { written += it }
        gate.open()
        gate.close()
        gate.offer("late")
        assertEquals(emptyList<String>(), written)
    }

    @Test
    fun `ためるサンプルの数に上限がある(音声のフォーマットが来ないとき、メモリを使い切らない)`() {
        val written = mutableListOf<String>()
        val gate = MuxerGate<String>(maxPending = 3) { written += it }
        repeat(5) { gate.offer("s$it") }
        gate.open()
        assertEquals(listOf("s2", "s3", "s4"), written) // 古いほうを捨てる
    }
}
