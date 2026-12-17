package ai.fd.thinklet.app.agent.ui.button

import org.junit.Assert.assertEquals
import org.junit.Test

class ButtonInputTest {
    private val log = mutableListOf<String>()
    private val detector =
        CenterKeyDetector(onSingle = { log += "single" }, onLong = { log += "long" })

    @Test
    fun `押して、すぐ離すと、単押し`() {
        detector.onKeyDown(repeatCount = 0)
        detector.onKeyUp(canceled = false)
        assertEquals(listOf("single"), log)
    }

    @Test
    fun `長押しの判定が出たら long を1回だけ出し、離しても単押しにはならない`() {
        detector.onKeyDown(repeatCount = 0)
        detector.onLongPress()
        detector.onKeyUp(canceled = false)
        assertEquals(listOf("long"), log)
    }

    @Test
    fun `長押しの判定が重ねて届いても、long は1回`() {
        detector.onKeyDown(0)
        detector.onLongPress()
        detector.onLongPress()
        detector.onKeyUp(false)
        assertEquals(listOf("long"), log)
    }

    @Test
    fun `押しっぱなしのリピート(repeat 1 以上)は、新しい押下とは扱わない`() {
        detector.onKeyDown(0)
        detector.onLongPress()
        detector.onKeyDown(1)
        detector.onKeyDown(2)
        detector.onKeyUp(false)
        assertEquals(listOf("long"), log)
    }

    @Test
    fun `キャンセルされた押下は、何も出さない`() {
        detector.onKeyDown(0)
        detector.onKeyUp(canceled = true)
        assertEquals(emptyList<String>(), log)
    }

    @Test
    fun `長押しの後の次の押下は、また単押しとして判定できる`() {
        detector.onKeyDown(0)
        detector.onLongPress()
        detector.onKeyUp(false)
        detector.onKeyDown(0)
        detector.onKeyUp(false)
        assertEquals(listOf("long", "single"), log)
    }

    @Test
    fun `key_config の action を、ボタンの種類に変える`() {
        assertEquals(
            ButtonPress.Single,
            ButtonIntents.toPress("ai.fd.thinklet.app.agent.ACTION_CENTER_SINGLE"),
        )
        assertEquals(
            ButtonPress.Long,
            ButtonIntents.toPress("ai.fd.thinklet.app.agent.ACTION_CENTER_LONG"),
        )
    }

    @Test
    fun `知らない action や null は、ボタンではない`() {
        assertEquals(null, ButtonIntents.toPress("android.intent.action.MAIN"))
        assertEquals(null, ButtonIntents.toPress(null))
    }
}
