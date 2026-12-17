package ai.fd.thinklet.app.agent.data.audio

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SharedMicSourceTest {
    private class FakeMic : TimedMicSource {
        var startCount = 0
        var stopCount = 0
        var running = false
        var failToStart = false
        private var onFrame: ((ByteArray, Long) -> Unit)? = null
        private var onError: (() -> Unit)? = null

        override fun start(onFrame: (ByteArray) -> Unit, onError: () -> Unit): Boolean =
            startTimed({ pcm, _ -> onFrame(pcm) }, onError)

        override fun startTimed(onFrame: (ByteArray, Long) -> Unit, onError: () -> Unit): Boolean {
            if (failToStart) return false
            startCount++
            running = true
            this.onFrame = onFrame
            this.onError = onError
            return true
        }

        override fun stop() {
            stopCount++
            running = false
        }

        fun frame(vararg bytes: Int, timeUs: Long = 0L) =
            onFrame!!(ByteArray(bytes.size) { bytes[it].toByte() }, timeUs)

        fun fail() = onError!!()
    }

    private val inner = FakeMic()
    private val mic = SharedMicSource(inner)
    private val conversation = mutableListOf<Int>()
    private val tap = mutableListOf<Int>()
    private var conversationErrors = 0
    private var tapErrors = 0

    private fun startConversation() =
        mic.start({ conversation += it[0].toInt() }, { conversationErrors++ })

    private val tapTimes = mutableListOf<Long>()

    private fun startTap() =
        mic.startTap(
            { pcm, timeUs ->
                tap += pcm[0].toInt()
                tapTimes += timeUs
            },
            { tapErrors++ },
        )

    @Test
    fun `会話だけなら、会話にだけ渡し、止めたら取り込みも止める`() {
        assertTrue(startConversation())
        inner.frame(1)
        assertEquals(listOf(1), conversation)
        assertEquals(emptyList<Int>(), tap)
        mic.stop()
        assertFalse(inner.running)
    }

    @Test
    fun `録画だけなら、録画にだけ渡し、止めたら取り込みも止める`() {
        assertTrue(startTap())
        inner.frame(2)
        assertEquals(listOf(2), tap)
        assertEquals(emptyList<Int>(), conversation)
        mic.stopTap()
        assertFalse(inner.running)
    }

    @Test
    fun `録画のあいだに会話が始まっても、取り込みを始め直さず、両方に渡す`() {
        startTap()
        assertTrue(startConversation())
        assertEquals(1, inner.startCount)
        inner.frame(3)
        assertEquals(listOf(3), conversation)
        assertEquals(listOf(3), tap)
    }

    @Test
    fun `会話が終わっても、録画が続くあいだは取り込みを止めない`() {
        startTap()
        startConversation()
        mic.stop()
        assertTrue(inner.running)
        inner.frame(4)
        assertEquals(emptyList<Int>(), conversation)
        assertEquals(listOf(4), tap)
        mic.stopTap()
        assertFalse(inner.running)
    }

    @Test
    fun `会話のあいだに録画が始まり、録画が止まっても、会話は続く`() {
        startConversation()
        assertTrue(startTap())
        assertEquals(1, inner.startCount)
        mic.stopTap()
        assertTrue(inner.running)
        inner.frame(5)
        assertEquals(listOf(5), conversation)
        assertEquals(emptyList<Int>(), tap)
    }

    @Test
    fun `取り込みを始められなければ false で、あとでやり直せる`() {
        inner.failToStart = true
        assertFalse(startConversation())
        assertFalse(startTap())
        inner.failToStart = false
        assertTrue(startTap())
        inner.frame(6)
        assertEquals(listOf(6), tap)
    }

    @Test
    fun `読み取りが止まったら、両方に知らせる`() {
        startConversation()
        startTap()
        inner.fail()
        assertEquals(1, conversationErrors)
        assertEquals(1, tapErrors)
    }

    @Test
    fun `止めていないものを止めても、何も起きない`() {
        mic.stop()
        mic.stopTap()
        assertEquals(0, inner.stopCount)
        startTap()
        mic.stop()
        assertTrue(inner.running)
    }

    @Test
    fun `会話を二度始めたら、あとのコールバックに置き換える(取り込みは1本)`() {
        startConversation()
        val second = mutableListOf<Int>()
        assertTrue(mic.start({ second += it[0].toInt() }, {}))
        inner.frame(7)
        assertEquals(emptyList<Int>(), conversation)
        assertEquals(listOf(7), second)
        assertEquals(1, inner.startCount)
    }

    @Test
    fun `録画には、取り込んだ時刻も渡す`() {
        startTap()
        inner.frame(1, timeUs = 123_456L)
        inner.frame(2, timeUs = 163_456L)
        assertEquals(listOf(123_456L, 163_456L), tapTimes)
    }

    @Test
    fun `読み取りが止まったあと、録画が残っていても、次の会話では取り込みを作り直す`() {
        startTap()
        startConversation()
        inner.fail()
        mic.stop() // 会話は、失敗で終わる。録画は、残る
        assertTrue(startConversation())
        assertEquals(2, inner.startCount)
        inner.frame(9)
        assertEquals(listOf(9), conversation)
    }

    @Test
    fun `stop は、実行中のコールバックが終わってから戻る(戻ったあとに、古い会話のフレームを送らない)`() {
        val inCallback = CountDownLatch(1)
        val release = CountDownLatch(1)
        val delivered = mutableListOf<Int>()
        mic.start(
            { pcm ->
                inCallback.countDown()
                release.await(5, TimeUnit.SECONDS)
                delivered += pcm[0].toInt()
            },
            {},
        )
        val capture = thread { inner.frame(1) }
        assertTrue(inCallback.await(5, TimeUnit.SECONDS))
        var stopped = false
        val stopper = thread {
            mic.stop()
            stopped = true
        }
        stopper.join(300)
        assertFalse("コールバックの実行中は、stop が戻らない", stopped)
        release.countDown()
        stopper.join(5000)
        capture.join(5000)
        assertTrue(stopped)
        assertEquals(listOf(1), delivered)
        inner.frame(2) // stop のあとのフレームは、渡らない
        assertEquals(listOf(1), delivered)
    }

    @Test
    fun `コールバックの中から stop しても、固まらない`() {
        mic.start({ mic.stop() }, {})
        val capture = thread { inner.frame(1) }
        capture.join(5000)
        assertFalse(capture.isAlive)
        assertEquals(1, inner.stopCount)
    }
}
