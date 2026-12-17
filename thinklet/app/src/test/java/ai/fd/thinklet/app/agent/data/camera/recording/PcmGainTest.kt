package ai.fd.thinklet.app.agent.data.camera.recording

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

class PcmGainTest {
    private fun pcm(vararg samples: Int): ByteArray {
        val out = ByteArray(samples.size * 2)
        samples.forEachIndexed { i, v ->
            out[i * 2] = (v and 0xFF).toByte()
            out[i * 2 + 1] = ((v shr 8) and 0xFF).toByte()
        }
        return out
    }

    @Test
    fun `サンプルを、倍率で大きくする(PCM16 のリトルエンディアン)`() {
        assertArrayEquals(pcm(400, -800, 0), PcmGain.apply(pcm(100, -200, 0), 4))
    }

    @Test
    fun `範囲を超えたら、頭打ちにする(割れた音にしない)`() {
        assertArrayEquals(pcm(32767, -32768), PcmGain.apply(pcm(20_000, -20_000), 4))
    }

    @Test
    fun `倍率 1 なら、そのまま`() {
        val input = pcm(1, -2, 3)
        assertArrayEquals(input, PcmGain.apply(input, 1))
    }

    @Test
    fun `元の配列は、書き換えない(会話に送る分は、そのまま)`() {
        val input = pcm(100, 200)
        PcmGain.apply(input, 4)
        assertArrayEquals(pcm(100, 200), input)
    }

    @Test
    fun `奇数バイトの端は、そのまま残す`() {
        val input = byteArrayOf(1, 0, 5)
        assertEquals(3, PcmGain.apply(input, 2).size)
    }
}
