package ai.fd.thinklet.app.agent.data.device

import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class VolumeMathTest {
    @Test
    fun `THINKLET の通話の系統(最大 5)の丸め`() {
        val expected = mapOf(0 to 1, 10 to 1, 30 to 2, 50 to 3, 70 to 4, 90 to 5, 100 to 5)
        for ((percent, index) in expected) {
            assertEquals("percent=$percent", index, VolumeMath.indexFor(percent, max = 5))
        }
    }

    @Test
    fun `段階を、割合に直す`() {
        assertEquals(listOf(20, 40, 60, 80, 100), (1..5).map { VolumeMath.percentOf(it, max = 5) })
    }

    @Test
    fun `最大が 15 の系統でも、範囲に収まる`() {
        assertEquals(1, VolumeMath.indexFor(0, max = 15))
        assertEquals(15, VolumeMath.indexFor(100, max = 15))
        assertEquals(8, VolumeMath.indexFor(50, max = 15)) // 7.5 は切り上げ
    }

    @Test
    fun `音量の範囲が無い端末(最大 0)では、割合は 0 で、設定は例外`() {
        assertEquals(0, VolumeMath.percentOf(0, max = 0))
        try {
            VolumeMath.indexFor(50, max = 0)
            fail()
        } catch (expected: IllegalStateException) {
            // ok
        }
    }
}
