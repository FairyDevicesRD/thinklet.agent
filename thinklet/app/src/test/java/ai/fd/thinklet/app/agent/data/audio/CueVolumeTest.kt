package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CueVolumeTest {
    @Test
    fun `カメラの通知音は、音量が下限(最大の約6割)より低ければ、下限まで上げる(最大 5 なら 3)`() {
        assertEquals(3, CueVolume.raisedIndex(Cue.CameraAction, current = 1, max = 5))
        assertEquals(3, CueVolume.raisedIndex(Cue.CameraAction, current = 2, max = 5))
    }

    @Test
    fun `下限以上なら、上げない`() {
        assertNull(CueVolume.raisedIndex(Cue.CameraAction, current = 3, max = 5))
        assertNull(CueVolume.raisedIndex(Cue.CameraAction, current = 5, max = 5))
    }

    @Test
    fun `最大が違う系統でも、割合で下限を決める`() {
        assertEquals(9, CueVolume.raisedIndex(Cue.CameraAction, current = 5, max = 15))
        assertNull(CueVolume.raisedIndex(Cue.CameraAction, current = 9, max = 15))
    }

    @Test
    fun `カメラ以外の通知音は、音量を変えない(装着者が決めた音量に従う)`() {
        for (cue in Cue.entries - Cue.CameraAction) {
            assertNull("$cue", CueVolume.raisedIndex(cue, current = 1, max = 5))
        }
    }

    @Test
    fun `音量の範囲が無い端末(最大 0 以下)では、何もしない`() {
        assertNull(CueVolume.raisedIndex(Cue.CameraAction, current = 0, max = 0))
    }
}
