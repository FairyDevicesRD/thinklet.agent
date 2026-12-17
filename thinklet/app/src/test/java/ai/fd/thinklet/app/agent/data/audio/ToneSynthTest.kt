package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import kotlin.math.abs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ToneSynthTest {
    private fun render(cue: Cue) = ToneSynth.render(cue)

    @Test
    fun `すべての通知音が、鳴る長さを持つ(短い音。2秒以内)`() {
        for (cue in Cue.entries) {
            val pcm = render(cue)
            val seconds = pcm.size.toDouble() / ToneSynth.SAMPLE_RATE
            assertTrue("$cue は空", pcm.isNotEmpty())
            assertTrue("$cue は長すぎる: ${seconds}s", seconds <= 2.0)
            assertTrue("$cue は短すぎる: ${seconds}s", seconds >= 0.1)
        }
    }

    @Test
    fun `振幅が、設計値(最大の約45%)に収まり、音が出ている`() {
        val designPeak = (0.45 * Short.MAX_VALUE).toInt()
        for (cue in Cue.entries) {
            val peak = render(cue).maxOf { abs(it.toInt()) }
            assertTrue("$cue の最大振幅=$peak(音が小さい)", peak > designPeak * 9 / 10)
            assertTrue("$cue の最大振幅=$peak(設計値 $designPeak を超えた)", peak <= designPeak + 1)
        }
    }

    @Test
    fun `隣り合うサンプルの差が小さい(つなぎ目や位相の飛びによる、プチッというノイズが無い)`() {
        // 最も高い 1175Hz でも、1サンプルの最大の変化は 2π·f/SR·振幅 ≒ 0.31·14800 ≒ 4600 程度
        for (cue in Cue.entries) {
            val pcm = render(cue)
            val maxStep = (1 until pcm.size).maxOf { abs(pcm[it] - pcm[it - 1]) }
            assertTrue("$cue の最大の差=$maxStep", maxStep < 5000)
        }
    }

    @Test
    fun `音の始めと終わりは、ゼロ付近(プチッというノイズを避ける)`() {
        for (cue in Cue.entries) {
            val pcm = render(cue)
            assertTrue("$cue の先頭", abs(pcm.first().toInt()) < 500)
            assertTrue("$cue の末尾", abs(pcm.last().toInt()) < 500)
        }
    }

    @Test
    fun `通知音は、種類ごとに違う`() {
        val rendered = Cue.entries.associateWith { render(it).toList() }
        for (a in Cue.entries) for (b in Cue.entries) {
            if (a != b) assertNotEquals("$a と $b が同じ", rendered[a], rendered[b])
        }
    }

    @Test
    fun `同じ通知音は、毎回同じ波形`() {
        assertEquals(render(Cue.Failure).toList(), render(Cue.Failure).toList())
    }

    @Test
    fun `カメラの通知音は、短い`() {
        val seconds = render(Cue.CameraAction).size.toDouble() / ToneSynth.SAMPLE_RATE
        assertTrue(seconds <= 0.4)
    }

    @Test
    fun `音の組み立て、周波数と長さ、無音`() {
        val tone = ToneSynth.tone(frequencyHz = 440.0, durationMs = 100)
        assertEquals(ToneSynth.SAMPLE_RATE / 10, tone.size)
        assertEquals(ToneSynth.SAMPLE_RATE / 20, ToneSynth.silence(durationMs = 50).size)
        assertTrue(ToneSynth.silence(50).all { it == 0.toShort() })
    }
}
