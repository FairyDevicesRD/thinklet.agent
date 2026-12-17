package ai.fd.thinklet.app.agent.data.ws

import java.io.File
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import okio.ByteString
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class AgentWebSocketClientTest {
    private lateinit var server: MockWebServer
    private lateinit var scope: CoroutineScope
    private val received = LinkedBlockingQueue<Any>() // サーバーが受けたもの(String / ByteArray)
    private val serverSockets = LinkedBlockingQueue<WebSocket>()
    private val events = Channel<ConnectionEvent>(Channel.UNLIMITED)

    @Volatile private var configHolder = ConnectionConfig("", "", "")

    private val helloAck =
        File(System.getProperty("protocol.dir"), "examples/valid/hello.ack-thinklet.json")
            .readText()

    @Before
    fun setUp() {
        server = MockWebServer().also { it.start() }
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }

    @After
    fun tearDown() {
        scope.cancel()
        server.shutdown()
    }

    /** 接続を1回受け付けるサーバー。`onOpen` で hello.ack を返す(`ackOnHello = true` のとき、hello を受けてから返す)。 */
    private fun enqueueUpgrade(ackOnHello: Boolean = true) {
        server.enqueue(
            MockResponse()
                .withWebSocketUpgrade(
                    object : WebSocketListener() {
                        override fun onOpen(webSocket: WebSocket, response: Response) {
                            serverSockets.add(webSocket)
                        }

                        override fun onMessage(webSocket: WebSocket, text: String) {
                            received.add(text)
                            if (ackOnHello && text.contains("\"type\":\"hello\""))
                                webSocket.send(helloAck)
                        }

                        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                            received.add(bytes.toByteArray())
                        }

                        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                            webSocket.close(code, reason)
                        }
                    }
                )
        )
    }

    private fun newClient(
        backoff: ReconnectBackoff = ReconnectBackoff(initialMs = 30, maxMs = 100),
        okHttpClient: OkHttpClient = OkHttpClient(),
    ): AgentWebSocketClient {
        configHolder =
            ConnectionConfig(
                url = server.url("/v1/ws").toString().replace("http://", "ws://"),
                deviceId = "thinklet-001",
                deviceToken = "change-me",
            )
        val client =
            AgentWebSocketClient(
                okHttpClient = okHttpClient,
                config = { configHolder },
                helloProvider = { cfg ->
                    "{\"type\":\"hello\",\"protocol_version\":1,\"device\":{\"id\":\"${cfg.deviceId}\"}}"
                },
                backoff = backoff,
            )
        scope.launch { client.events.collect { events.trySend(it) } }
        return client
    }

    private fun <T> next(channel: Channel<T>, timeoutMs: Long = 5000): T = runBlocking {
        withTimeout(timeoutMs) { channel.receive() }
    }

    private inline fun <reified T : ConnectionEvent> nextEvent(): T {
        while (true) {
            val event = next(events)
            if (event is T) return event
        }
    }

    @Test
    fun `認証のヘッダを付けて接続し、最初に hello を送る`() {
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        val request = server.takeRequest(5, TimeUnit.SECONDS)!!
        assertEquals("Bearer change-me", request.getHeader("Authorization"))
        assertEquals("thinklet-001", request.getHeader("Device-Id"))
        assertEquals("1", request.getHeader("Protocol-Version"))
        assertTrue(request.getHeader("Client-Id")!!.isNotBlank())
        // hello の device.id は、同じ接続の Device-Id ヘッダと同じ設定から作る(一致しないと、サーバーが拒否する)
        assertEquals(
            """{"type":"hello","protocol_version":1,"device":{"id":"thinklet-001"}}""",
            received.poll(5, TimeUnit.SECONDS),
        )
        client.stop()
    }

    @Test
    fun `hello ack を受けたら Ready を通知する`() {
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        val ready = nextEvent<ConnectionEvent.Ready>()
        assertEquals("s-abc", ready.ack.sessionId)
        client.stop()
    }

    @Test
    fun `テキストメッセージは解析して流し、壊れたものは捨てる`() {
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        val socket = serverSockets.poll(5, TimeUnit.SECONDS)!!
        socket.send("{not json")
        socket.send("""{"type":"state","state":"speaking"}""")
        val message = nextEvent<ConnectionEvent.Message>()
        assertEquals(ServerMessage.State(AgentState.Speaking), message.message)
        client.stop()
    }

    @Test
    fun `0x02 の音声だけをペイロードにして流す`() {
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        val socket = serverSockets.poll(5, TimeUnit.SECONDS)!!
        socket.send(ByteString.of(0x09, 1, 1)) // 未知の種別は無視
        socket.send(ByteString.of(0x02, 7, 8))
        val audio = nextEvent<ConnectionEvent.AgentAudio>()
        assertArrayEquals(byteArrayOf(7, 8), audio.pcm)
        client.stop()
    }

    @Test
    fun `送ったテキストと音声は、順序を保ってサーバーに届く`() {
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        received.clear()
        assertTrue(client.sendText(ClientMessages.conversationStart()))
        assertTrue(client.sendMicAudio(byteArrayOf(1, 2)))
        assertTrue(client.sendText(ClientMessages.interrupt()))
        assertEquals("""{"type":"conversation.start"}""", received.poll(5, TimeUnit.SECONDS))
        assertArrayEquals(byteArrayOf(0x01, 1, 2), received.poll(5, TimeUnit.SECONDS) as ByteArray)
        assertEquals("""{"type":"interrupt"}""", received.poll(5, TimeUnit.SECONDS))
        client.stop()
    }

    @Test
    fun `接続していないときの送信は false を返す`() {
        val client = newClient()
        assertEquals(false, client.sendText("x"))
        assertEquals(false, client.sendMicAudio(byteArrayOf(1)))
    }

    @Test
    fun `サーバーに切られたら Lost を通知して、再接続して、もう一度 Ready になる`() {
        enqueueUpgrade()
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        serverSockets.poll(5, TimeUnit.SECONDS)!!.close(1000, "bye")
        val lost = nextEvent<ConnectionEvent.Lost>()
        assertEquals(false, lost.authFailed)
        assertEquals("hello.ack を受けた後に切れた", true, lost.wasReady)
        nextEvent<ConnectionEvent.Ready>()
        assertEquals(2, server.requestCount)
        client.stop()
    }

    @Test
    fun `認証に失敗(401)したら authFailed の Lost を通知して、待ってから再試行する`() {
        server.enqueue(MockResponse().setResponseCode(401))
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        val lost = nextEvent<ConnectionEvent.Lost>()
        assertEquals(true, lost.authFailed)
        assertEquals("接続できなかった(hello.ack を受けていない)", false, lost.wasReady)
        nextEvent<ConnectionEvent.Ready>()
        client.stop()
    }

    @Test
    fun `reconnect すると、切断して、新しい設定(Device-Id)で、つなぎ直す`() {
        enqueueUpgrade()
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        server.takeRequest(5, TimeUnit.SECONDS)
        configHolder = configHolder.copy(deviceId = "thinklet-002")
        client.reconnect()
        nextEvent<ConnectionEvent.Ready>()
        val second = server.takeRequest(5, TimeUnit.SECONDS)!!
        assertEquals("thinklet-002", second.getHeader("Device-Id"))
        client.stop()
    }

    @Test
    fun `接続が確立する前(Upgrade の応答待ち)でも、reconnect で、待つのをやめて、つなぎ直す`() {
        // 1 回目: Upgrade に、いつまでも答えない旧サーバー(読み取りの期限なし)
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        enqueueUpgrade()
        val client =
            newClient(
                okHttpClient = OkHttpClient.Builder().readTimeout(0, TimeUnit.MILLISECONDS).build()
            )
        client.start(scope)
        server.takeRequest(5, TimeUnit.SECONDS) // 1 回目の試行が、サーバーに届いた
        client.reconnect()
        nextEvent<ConnectionEvent.Ready>()
        client.stop()
    }

    @Test
    fun `接続に使えない設定(不正な URL)でも、アプリは落ちず、Lost を通知して、設定が直れば、つながる`() {
        enqueueUpgrade()
        val client = newClient() // newClient() が設定を作るので、そのあとで、使えない設定に差し替える
        configHolder = ConnectionConfig("ws://host:99999/v1/ws", "thinklet-001", "change-me")
        client.start(scope)
        val lost = nextEvent<ConnectionEvent.Lost>()
        assertEquals("接続できなかった", false, lost.wasReady)
        // 設定を直したら、次の試行でつながる
        configHolder =
            ConnectionConfig(
                server.url("/v1/ws").toString().replace("http://", "ws://"),
                "thinklet-001",
                "change-me",
            )
        nextEvent<ConnectionEvent.Ready>()
        client.stop()
    }

    @Test
    fun `stop したら、切断して、再接続しない`() {
        enqueueUpgrade()
        enqueueUpgrade()
        val client = newClient()
        client.start(scope)
        nextEvent<ConnectionEvent.Ready>()
        client.stop()
        // stop 後の 600ms の間に、Ready が来ないこと
        val extra = runBlocking {
            withTimeoutOrNull(600) {
                var ready: ConnectionEvent.Ready? = null
                while (ready == null) {
                    val event = events.receive()
                    if (event is ConnectionEvent.Ready) ready = event
                }
                ready
            }
        }
        assertNull(extra)
        assertEquals(1, server.requestCount)
    }
}
