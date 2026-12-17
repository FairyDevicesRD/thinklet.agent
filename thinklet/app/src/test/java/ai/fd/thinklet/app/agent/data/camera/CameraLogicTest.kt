package ai.fd.thinklet.app.agent.data.camera

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CameraLogicTest {
    // ---- 縮小 ----

    @Test
    fun `長辺が上限以下なら、そのまま`() {
        assertEquals(Size2D(640, 480), ImageSizing.fit(640, 480, maxEdge = 640))
        assertEquals(Size2D(320, 240), ImageSizing.fit(320, 240, maxEdge = 640))
    }

    @Test
    fun `長辺が上限を超えたら、縦横比を保って縮小する(横長・縦長)`() {
        assertEquals(Size2D(640, 480), ImageSizing.fit(1280, 960, maxEdge = 640))
        assertEquals(Size2D(480, 640), ImageSizing.fit(960, 1280, maxEdge = 640))
        assertEquals(Size2D(640, 360), ImageSizing.fit(1920, 1080, maxEdge = 640))
    }

    @Test
    fun `上限が 0 以下や、寸法が 0 以下は不正`() {
        for ((w, h, m) in listOf(Triple(0, 10, 640), Triple(10, 0, 640), Triple(10, 10, 0))) {
            try {
                ImageSizing.fit(w, h, m)
                org.junit.Assert.fail("$w,$h,$m")
            } catch (expected: IllegalArgumentException) {
                // ok
            }
        }
    }

    @Test
    fun `送る JPEG の長辺の上限は、サーバーの上限とカメラの上限の小さい方`() {
        assertEquals(640, ImageSizing.limit(serverMaxEdge = 640, cameraMaxEdge = 1280))
        assertEquals(1280, ImageSizing.limit(serverMaxEdge = 1280, cameraMaxEdge = 1280))
        assertEquals(800, ImageSizing.limit(serverMaxEdge = 1280, cameraMaxEdge = 800))
    }

    // ---- フレームの間引き ----

    @Test
    fun `1fps なら、1秒に1枚だけ通す`() {
        val sampler = FrameSampler(fps = 1)
        assertTrue(sampler.shouldSend(nowMs = 0))
        assertFalse(sampler.shouldSend(nowMs = 33))
        assertFalse(sampler.shouldSend(nowMs = 500))
        assertFalse(sampler.shouldSend(nowMs = 999))
        assertTrue(sampler.shouldSend(nowMs = 1000))
        assertFalse(sampler.shouldSend(nowMs = 1010))
    }

    @Test
    fun `2fps なら、500ms 以上空いたら通す`() {
        val sampler = FrameSampler(fps = 2)
        assertTrue(sampler.shouldSend(0))
        assertFalse(sampler.shouldSend(499))
        assertTrue(sampler.shouldSend(500))
    }

    @Test
    fun `fps が 0 以下なら、何も通さない`() {
        val sampler = FrameSampler(fps = 0)
        assertFalse(sampler.shouldSend(0))
        assertFalse(sampler.shouldSend(10_000))
    }

    @Test
    fun `reset したら、次のフレームをすぐ通す`() {
        val sampler = FrameSampler(fps = 1)
        assertTrue(sampler.shouldSend(0))
        sampler.reset()
        assertTrue(sampler.shouldSend(10))
    }

    // ---- カメラの使用とLED ----

    @Test
    fun `どれか1つでもカメラを使っていれば、LED は点灯し、全部止まったら消える`() {
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        usage.acquire(CameraReason.Stream)
        usage.acquire(CameraReason.Recording)
        usage.release(CameraReason.Stream)
        assertEquals("まだ録画中", listOf(true), log)
        usage.release(CameraReason.Recording)
        assertEquals(listOf(true, false), log)
    }

    @Test
    fun `同じ理由が重なったら、すべて release されるまでカメラを使い続ける(先に終わった方が落とさない)`() {
        // 並列の tool_call(take_snapshot と take_photo は、どちらも Photo)
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        usage.acquire(CameraReason.Photo)
        usage.acquire(CameraReason.Photo)
        usage.release(CameraReason.Photo)
        assertEquals("1件がまだ撮影中", listOf(true), log)
        assertTrue(usage.isActive)
        assertTrue(usage.isUsedFor(CameraReason.Photo))
        usage.release(CameraReason.Photo)
        assertEquals(listOf(true, false), log)
        assertFalse(usage.isActive)
    }

    @Test
    fun `LED の切り替えは、使用中かどうかが変わったときだけ(重なっても繰り返さない)`() {
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        repeat(3) { usage.acquire(CameraReason.Photo) }
        repeat(3) { usage.release(CameraReason.Photo) }
        assertEquals(listOf(true, false), log)
    }

    @Test
    fun `release が acquire より多くても、マイナスにならない(余分な release は無視する)`() {
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        usage.acquire(CameraReason.Stream)
        usage.release(CameraReason.Stream)
        usage.release(CameraReason.Stream) // 余分
        usage.acquire(CameraReason.Stream)
        assertEquals(listOf(true, false, true), log)
        assertTrue(usage.isUsedFor(CameraReason.Stream))
        usage.release(CameraReason.Stream)
        assertFalse(usage.isActive)
    }

    @Test
    fun `使っていない理由の release は、何もしない`() {
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        usage.release(CameraReason.Recording)
        assertEquals(emptyList<Boolean>(), log)
        assertFalse(usage.isActive)
    }

    @Test
    fun `使用中かどうかと、使っている理由を取れる`() {
        val usage = CameraUsage {}
        assertFalse(usage.isActive)
        usage.acquire(CameraReason.Photo)
        assertTrue(usage.isActive)
        assertTrue(usage.isUsedFor(CameraReason.Photo))
        assertFalse(usage.isUsedFor(CameraReason.Stream))
    }

    @Test
    fun `releaseAll で、すべて止めて LED を消す`() {
        val log = mutableListOf<Boolean>()
        val usage = CameraUsage { log += it }
        usage.acquire(CameraReason.Stream)
        usage.acquire(CameraReason.Recording)
        usage.releaseAll()
        assertEquals(listOf(true, false), log)
        assertFalse(usage.isActive)
    }
}
