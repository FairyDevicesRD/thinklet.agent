package ai.fd.thinklet.app.agent.domain.statemachine

/** 音声案内の種類(文言は `data/tts/VoicePhrases`)。 */
enum class VoicePhrase {
    ConnectFailed,
    AuthFailed,
    Disconnected,
    Reconnected,
    Busy,
}

/** 装着者への案内。`cue`(効果音)と `phrase`(音声案内)を、続けて鳴らす。`cue` が null なら、音声案内だけ。 */
data class Announcement(val cue: Cue?, val phrase: VoicePhrase)

/**
 * 接続の問題を、いつ、何で知らせるかの判定。副作用を持たない。
 * - **1回の途切れでは、1回だけ話す**(再試行のたびに、繰り返さない)。ただし、「接続できない」の後に、原因が 「認証エラー」と分かったときだけ、より具体的な案内をもう1回する。
 * - 話すのは、短い猶予の後(`onLost` が返した種類を、猶予の後に `confirm` する)。猶予のあいだに直れば、話さない(瞬断)。
 * - 話した後に直ったときだけ、「接続しました」と知らせる。起動時の最初の接続では知らせない。
 */
class ConnectionAnnouncer {
    enum class Kind {
        ConnectFailed,
        AuthFailed,
        Disconnected,
    }

    private var announced: Kind? = null
    private var pending: Kind? = null
    private var pendingCueAlreadyPlayed = false

    /**
     * 接続が切れた(または、接続できなかった)。猶予の後に `confirm` すべき種類を返す(話す必要がなければ null)。 `cueAlreadyPlayed`:
     * 切断の音を、すでに鳴らした(会話中の切断は、状態機械が鳴らす)。
     */
    fun onLost(authFailed: Boolean, wasReady: Boolean, cueAlreadyPlayed: Boolean): Kind? {
        val kind =
            when {
                authFailed -> Kind.AuthFailed
                wasReady -> Kind.Disconnected
                else -> Kind.ConnectFailed
            }
        // 1回の途切れでは、最初の種類を保つ。認証エラーと分かったときだけ、より具体的な案内に切り替える
        val current = announced ?: pending
        if (current != null && !(kind == Kind.AuthFailed && current != Kind.AuthFailed)) return null
        pending = kind
        pendingCueAlreadyPlayed = cueAlreadyPlayed
        return kind
    }

    /** 猶予が過ぎた。まだ話す必要があれば(その間に直っていなければ)、案内を返す。 */
    fun confirm(kind: Kind): Announcement? {
        if (pending != kind) return null
        pending = null
        announced = kind
        return when (kind) {
            Kind.ConnectFailed -> Announcement(Cue.Failure, VoicePhrase.ConnectFailed)
            Kind.AuthFailed -> Announcement(Cue.Failure, VoicePhrase.AuthFailed)
            Kind.Disconnected ->
                Announcement(
                    if (pendingCueAlreadyPlayed) null else Cue.Disconnected,
                    VoicePhrase.Disconnected,
                )
        }
    }

    /** 途切れの記憶を消す(サービスの停止・再開のとき)。 */
    fun reset() {
        announced = null
        pending = null
        pendingCueAlreadyPlayed = false
    }

    /** 接続できた(`hello.ack`)。話した後に直ったときだけ、知らせる。 */
    fun onReady(): Announcement? {
        val hadAnnounced = announced != null
        announced = null
        pending = null
        return if (hadAnnounced) Announcement(Cue.Reconnected, VoicePhrase.Reconnected) else null
    }
}
