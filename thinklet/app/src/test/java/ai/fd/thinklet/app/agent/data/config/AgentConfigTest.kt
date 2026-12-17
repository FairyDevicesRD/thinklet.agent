package ai.fd.thinklet.app.agent.data.config

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class AgentConfigTest {
    @get:Rule val tmp = TemporaryFolder()

    private val base =
        AgentConfig(
            serverUrl = "ws://base:8080/v1/ws",
            deviceId = "dev-base",
            deviceToken = "tok-base",
        )

    // ---- パーサー ----

    @Test
    fun `すべての項目があれば、BuildConfig の初期値を上書きする`() {
        val config =
            AgentConfigParser.parse(
                """{"server_url":"ws://10.0.0.5:8081/v1/ws","device_id":"thinklet-002","device_token":"secret"}""",
                base,
            )
        assertEquals(AgentConfig("ws://10.0.0.5:8081/v1/ws", "thinklet-002", "secret"), config)
    }

    @Test
    fun `書いていない項目は、初期値のまま`() {
        val config = AgentConfigParser.parse("""{"server_url":"ws://10.0.0.5:8081/v1/ws"}""", base)
        assertEquals("ws://10.0.0.5:8081/v1/ws", config.serverUrl)
        assertEquals("dev-base", config.deviceId)
        assertEquals("tok-base", config.deviceToken)
    }

    @Test
    fun `空文字や空白だけの項目は、無いものとして扱う`() {
        val config =
            AgentConfigParser.parse(
                """{"server_url":"  ","device_id":"","device_token":"new"}""",
                base,
            )
        assertEquals(base.serverUrl, config.serverUrl)
        assertEquals(base.deviceId, config.deviceId)
        assertEquals("new", config.deviceToken)
    }

    @Test
    fun `前後の空白(改行)は取り除く`() {
        val config = AgentConfigParser.parse("{\"server_url\":\" ws://h:1/v1/ws\\n\"}", base)
        assertEquals("ws://h:1/v1/ws", config.serverUrl)
    }

    @Test
    fun `知らない項目は、無視する(将来の項目、コメント代わり)`() {
        val config =
            AgentConfigParser.parse("""{"note":"hello","server_url":"ws://h:1/v1/ws"}""", base)
        assertEquals("ws://h:1/v1/ws", config.serverUrl)
    }

    @Test
    fun `launch_apps を書かなければ、デモ用の既定(近接センサーのアプリだけ)`() {
        assertEquals(listOf("proximitychecker"), AgentConfigParser.parse("{}", base).launchApps)
    }

    @Test
    fun `launch_apps で、起動を許す(許可リストの)アプリを選べる`() {
        val config =
            AgentConfigParser.parse("""{"launch_apps":["soundcompass","proximitychecker"]}""", base)
        assertEquals(listOf("soundcompass", "proximitychecker"), config.launchApps)
        assertEquals(
            emptyList<String>(),
            AgentConfigParser.parse("""{"launch_apps":[]}""", base).launchApps,
        )
    }

    @Test
    fun `launch_apps が配列でない・文字列でない・知らないアプリなら、例外`() {
        for (text in
            listOf(
                """{"launch_apps":"soundcompass"}""",
                """{"launch_apps":[1]}""",
                """{"launch_apps":["settings"]}""",
            )) {
            try {
                AgentConfigParser.parse(text, base)
                org.junit.Assert.fail("should reject: $text")
            } catch (e: ConfigException) {
                assertTrue(e.message!!.contains("launch_apps"))
            }
        }
    }

    @Test
    fun `recording の audio を書かなければ、録画に音声を入れる(既定は true)`() {
        assertTrue(AgentConfigParser.parse("{}", base).recordingAudio)
        assertTrue(AgentConfigParser.parse("""{"recording":{}}""", base).recordingAudio)
    }

    @Test
    fun `recording の audio を false にすると、録画は音声なし`() {
        assertFalse(
            AgentConfigParser.parse("""{"recording":{"audio":false}}""", base).recordingAudio
        )
        assertTrue(AgentConfigParser.parse("""{"recording":{"audio":true}}""", base).recordingAudio)
    }

    @Test
    fun `recording が、オブジェクトでない・audio が真偽値でないなら、例外`() {
        for (text in
            listOf(
                """{"recording":true}""",
                """{"recording":{"audio":"yes"}}""",
                """{"recording":{"audio":1}}""",
            )) {
            try {
                AgentConfigParser.parse(text, base)
                org.junit.Assert.fail("should reject: $text")
            } catch (e: ConfigException) {
                assertTrue(e.message!!.contains("recording"))
            }
        }
    }

    @Test
    fun `JSON として壊れていたら、例外`() {
        try {
            AgentConfigParser.parse("{server_url:", base)
            org.junit.Assert.fail()
        } catch (expected: ConfigException) {
            assertTrue(expected.message!!.isNotEmpty())
        }
    }

    @Test
    fun `JSON の解析エラーの文章に、入力の中身(トークン)を含めない`() {
        val secret = "SECRET-TOKEN-1234"
        try {
            AgentConfigParser.parse("""{"device_token": "$secret",, "device_id": "x"}""", base)
            org.junit.Assert.fail()
        } catch (expected: ConfigException) {
            assertFalse(expected.message!!.contains(secret))
            assertFalse(expected.cause?.message.orEmpty().contains(secret))
        }
    }

    @Test
    fun `server_url が ws か wss でなければ、例外(貼り間違いに気づく)`() {
        try {
            AgentConfigParser.parse("""{"server_url":"http://h:1/v1/ws"}""", base)
            org.junit.Assert.fail()
        } catch (expected: ConfigException) {
            assertTrue(expected.message!!.contains("server_url"))
        }
    }

    @Test
    fun `接続に使えない URL(ポートに文字、範囲外のポート、空白)は、例外(接続の組み立てで、アプリが落ちない)`() {
        for (bad in
            listOf(
                "ws://192.0.2.10:8081v1/ws",
                "ws://host:99999/v1/ws",
                "ws://ho st:8080/v1/ws",
                "ws://",
                "wss:///v1/ws",
            )) {
            try {
                AgentConfigParser.parse("{\"server_url\":\"$bad\"}", base)
                org.junit.Assert.fail("$bad は拒否されるべき")
            } catch (expected: ConfigException) {
                assertTrue(expected.message!!.contains("server_url"))
            }
        }
    }

    @Test
    fun `使える URL は、通る(ホスト名、IP、ポート、パス、wss)`() {
        for (ok in
            listOf(
                "ws://192.0.2.10:8081/v1/ws",
                "wss://example.com/v1/ws",
                "ws://mac.local:8080/v1/ws",
                "ws://[::1]:8080/v1/ws",
            )) {
            assertEquals(ok, AgentConfigParser.parse("{\"server_url\":\"$ok\"}", base).serverUrl)
        }
    }

    @Test
    fun `device_id と device_token は、HTTP ヘッダに入れられる文字(ASCII)だけ(日本語や制御文字は例外)`() {
        for (key in listOf("device_id", "device_token")) {
            for (bad in listOf("シンクレット", "id\\u0001x", "全角　空白")) {
                try {
                    AgentConfigParser.parse("{\"$key\":\"$bad\"}", base)
                    org.junit.Assert.fail("$key=$bad は拒否されるべき")
                } catch (expected: ConfigException) {
                    assertTrue(expected.message!!.contains(key))
                }
            }
        }
        // MAC アドレス形式の ID(ESP32)は、通る
        assertEquals(
            "aa:bb:cc:dd:ee:ff",
            AgentConfigParser.parse("{\"device_id\":\"aa:bb:cc:dd:ee:ff\"}", base).deviceId,
        )
    }

    @Test
    fun `項目が文字列でなければ、例外`() {
        try {
            AgentConfigParser.parse("""{"device_id":123}""", base)
            org.junit.Assert.fail()
        } catch (expected: ConfigException) {
            assertTrue(expected.message!!.contains("device_id"))
        }
    }

    // ---- ストア(ファイルの有無、再読み込み) ----

    private fun storeWith(file: File) = ConfigStore(base) { file }

    @Test
    fun `ファイルが無ければ、初期値`() {
        val store = storeWith(File(tmp.root, "agent_config.json"))
        assertEquals(base, store.config.value)
        assertNull(store.lastError)
    }

    @Test
    fun `ファイルがあれば、その内容が優先される`() {
        val file =
            tmp.newFile("agent_config.json").apply {
                writeText("""{"server_url":"ws://h:9/v1/ws"}""")
            }
        val store = storeWith(file)
        assertEquals("ws://h:9/v1/ws", store.config.value.serverUrl)
    }

    @Test
    fun `reload で、変わったら true を返し、設定を更新する`() {
        val file = tmp.newFile("agent_config.json").apply { writeText("""{"device_id":"a"}""") }
        val store = storeWith(file)
        file.writeText("""{"device_id":"b"}""")
        assertTrue(store.reload())
        assertEquals("b", store.config.value.deviceId)
    }

    @Test
    fun `reload で、変わっていなければ false(接続を張り直さない)`() {
        val file = tmp.newFile("agent_config.json").apply { writeText("""{"device_id":"a"}""") }
        val store = storeWith(file)
        assertFalse(store.reload())
    }

    @Test
    fun `ファイルを消したら、初期値に戻る`() {
        val file = tmp.newFile("agent_config.json").apply { writeText("""{"device_id":"a"}""") }
        val store = storeWith(file)
        file.delete()
        assertTrue(store.reload())
        assertEquals(base, store.config.value)
    }

    @Test
    fun `壊れたファイル(書き込み途中など)は、直前の正しい設定を保ち、エラーを記録する`() {
        val file = tmp.newFile("agent_config.json").apply { writeText("""{"device_id":"good"}""") }
        val store = storeWith(file)
        file.writeText("""{"device_id":""") // 書き込み途中
        assertFalse(store.reload())
        assertEquals("good", store.config.value.deviceId)
        assertNotNull(store.lastError)
        // 直ったら、エラーが消える
        file.writeText("""{"device_id":"fixed"}""")
        assertTrue(store.reload())
        assertEquals("fixed", store.config.value.deviceId)
        assertNull(store.lastError)
    }

    @Test
    fun `壊れた設定の理由を、画面に出せるよう、error として公開する(直ったら消える)`() {
        val file =
            tmp.newFile("agent_config.json").apply { writeText("""{"server_url":"http://x"}""") }
        val store = storeWith(file)
        assertNotNull(store.error.value)
        assertTrue(store.error.value!!.contains("server_url"))
        file.writeText("""{"server_url":"ws://h:1/v1/ws"}""")
        store.reload()
        assertNull(store.error.value)
    }

    @Test
    fun `外部ファイル領域が使えない(null)ときは、初期値`() {
        val store = ConfigStore(base) { null }
        assertEquals(base, store.config.value)
        assertFalse(store.reload())
    }

    @Test
    fun `設定の要約(デモ表示用)は、トークンの中身を含めない`() {
        assertFalse(base.toString().contains("tok-base"))
    }
}
