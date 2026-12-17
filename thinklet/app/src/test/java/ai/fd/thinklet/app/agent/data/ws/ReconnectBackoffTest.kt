package ai.fd.thinklet.app.agent.data.ws

import org.junit.Assert.assertEquals
import org.junit.Test

class ReconnectBackoffTest {
    @Test
    fun `1秒から倍々に増えて、10秒で頭打ちになる`() {
        val backoff = ReconnectBackoff()
        assertEquals(
            listOf(1000L, 2000L, 4000L, 8000L, 10000L, 10000L),
            List(6) { backoff.nextDelayMs() },
        )
    }

    @Test
    fun `接続できたら最初の待ち時間に戻る`() {
        val backoff = ReconnectBackoff()
        repeat(3) { backoff.nextDelayMs() }
        backoff.reset()
        assertEquals(1000L, backoff.nextDelayMs())
    }

    @Test
    fun `初期値と上限は指定できる`() {
        val backoff = ReconnectBackoff(initialMs = 50, maxMs = 120)
        assertEquals(listOf(50L, 100L, 120L, 120L), List(4) { backoff.nextDelayMs() })
    }
}
