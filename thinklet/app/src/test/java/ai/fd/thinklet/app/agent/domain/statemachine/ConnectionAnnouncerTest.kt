package ai.fd.thinklet.app.agent.domain.statemachine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ConnectionAnnouncerTest {
    private val announcer = ConnectionAnnouncer()

    private fun announced(kind: ConnectionAnnouncer.Kind?): Announcement? =
        kind?.let { announcer.confirm(it) }

    @Test
    fun `一度も接続できていないとき(サーバーに繋がらない)は、警告音と音声案内`() {
        val kind = announcer.onLost(authFailed = false, wasReady = false, cueAlreadyPlayed = false)
        assertEquals(ConnectionAnnouncer.Kind.ConnectFailed, kind)
        assertEquals(Announcement(Cue.Failure, VoicePhrase.ConnectFailed), announced(kind))
    }

    @Test
    fun `認証に失敗したら、警告音と、設定を確認する音声案内`() {
        val kind = announcer.onLost(authFailed = true, wasReady = false, cueAlreadyPlayed = false)
        assertEquals(Announcement(Cue.Failure, VoicePhrase.AuthFailed), announced(kind))
    }

    @Test
    fun `接続できていたのに切れたら、切断の音と音声案内`() {
        val kind = announcer.onLost(authFailed = false, wasReady = true, cueAlreadyPlayed = false)
        assertEquals(Announcement(Cue.Disconnected, VoicePhrase.Disconnected), announced(kind))
    }

    @Test
    fun `会話中の切断は、状態機械が切断の音を鳴らし済みなので、音声案内だけ`() {
        val kind = announcer.onLost(authFailed = false, wasReady = true, cueAlreadyPlayed = true)
        assertEquals(Announcement(cue = null, phrase = VoicePhrase.Disconnected), announced(kind))
    }

    @Test
    fun `1回の途切れでは、1回だけ話す(再試行のたびに、繰り返さない)`() {
        val first = announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false)
        announced(first)
        assertNull(announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false))
        assertNull(announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false))
    }

    @Test
    fun `接続できない、から、認証エラーと分かったら、より具体的な案内をもう1回する`() {
        announced(announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false))
        val upgraded =
            announcer.onLost(authFailed = true, wasReady = false, cueAlreadyPlayed = false)
        assertEquals(Announcement(Cue.Failure, VoicePhrase.AuthFailed), announced(upgraded))
    }

    @Test
    fun `猶予のあいだの再試行の失敗で、最初の種類(切れた)を上書きしない`() {
        // 切れた直後に、再試行が失敗しても、「通信が切れました」と話す(「接続できません」に変えない)
        val first = announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false)
        assertNull(announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false))
        assertNull(announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false))
        assertEquals(Announcement(Cue.Disconnected, VoicePhrase.Disconnected), announced(first))
    }

    @Test
    fun `猶予のあいだに、認証エラーと分かったら、より具体的な案内に切り替える`() {
        val first = announcer.onLost(false, wasReady = false, cueAlreadyPlayed = false)
        val upgraded =
            announcer.onLost(authFailed = true, wasReady = false, cueAlreadyPlayed = false)
        assertEquals(ConnectionAnnouncer.Kind.AuthFailed, upgraded)
        assertNull("古い種類は、もう話さない", announced(first))
        assertEquals(Announcement(Cue.Failure, VoicePhrase.AuthFailed), announced(upgraded))
    }

    @Test
    fun `reset したら、途切れの記憶を消す(サービスの再生成のあと、前の状態を引きずらない)`() {
        announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false) // 猶予の途中
        announcer.reset()
        assertEquals(
            ConnectionAnnouncer.Kind.Disconnected,
            announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false),
        )
    }

    @Test
    fun `話した後に reset したら、直っても、接続しましたとは知らせない`() {
        announced(announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false))
        announcer.reset()
        assertNull(announcer.onReady())
    }

    @Test
    fun `話してから直ったら、接続しましたと知らせる`() {
        announced(announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false))
        assertEquals(Announcement(Cue.Reconnected, VoicePhrase.Reconnected), announcer.onReady())
    }

    @Test
    fun `話す前に直った(瞬断)なら、何も知らせない`() {
        announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false) // 待ち時間のうちに
        assertNull(announcer.onReady())
    }

    @Test
    fun `起動して最初に接続できたときは、知らせない`() {
        assertNull(announcer.onReady())
    }

    @Test
    fun `直った後の、次の途切れは、また話す`() {
        announced(announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false))
        announcer.onReady()
        assertEquals(
            Announcement(Cue.Disconnected, VoicePhrase.Disconnected),
            announced(announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false)),
        )
    }

    @Test
    fun `直った後の、2回目の Ready は、知らせない`() {
        announced(announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false))
        announcer.onReady()
        assertNull(announcer.onReady())
    }

    @Test
    fun `話す必要がなくなっていたら(すでに直った)、confirm は何も返さない`() {
        val kind = announcer.onLost(false, wasReady = true, cueAlreadyPlayed = false)
        announcer.onReady() // 待ち時間のうちに直った
        assertNull(announced(kind))
    }
}
