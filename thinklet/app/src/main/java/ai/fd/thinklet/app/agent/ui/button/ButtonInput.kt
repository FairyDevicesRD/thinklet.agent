package ai.fd.thinklet.app.agent.ui.button

enum class ButtonPress {
    Single,
    Long,
}

/**
 * center ボタン(`KEYCODE_CAMERA`)のキーイベントから、単押しと長押しを判定する(候補A。アプリが前面のとき)。
 * 長押しの判定は、OS(`FLAG_LONG_PRESS`、約500ms)に任せる。実機で確認済み。
 */
class CenterKeyDetector(private val onSingle: () -> Unit, private val onLong: () -> Unit) {
    private var longFired = false

    fun onKeyDown(repeatCount: Int) {
        if (repeatCount == 0) longFired = false
    }

    fun onLongPress() {
        if (longFired) return
        longFired = true
        onLong()
    }

    fun onKeyUp(canceled: Boolean) {
        if (!longFired && !canceled) onSingle()
        longFired = false
    }
}

/** `key_config.json` の `action-name` を、ボタンの種類に変える(候補B。ランチャーが前面のとき。`key_config.example.json`)。 */
object ButtonIntents {
    const val ACTION_CENTER_SINGLE = "ai.fd.thinklet.app.agent.ACTION_CENTER_SINGLE"
    const val ACTION_CENTER_LONG = "ai.fd.thinklet.app.agent.ACTION_CENTER_LONG"

    fun toPress(action: String?): ButtonPress? =
        when (action) {
            ACTION_CENTER_SINGLE -> ButtonPress.Single
            ACTION_CENTER_LONG -> ButtonPress.Long
            else -> null
        }
}
