package ai.fd.thinklet.app.agent.data.camera

/**
 * 会話中の映像ストリーム(`0x03`)。`conversation.started` の後に開始し、会話が終わったら止める。 フレームは、`hello.ack.video` の fps
 * に間引き、長辺の上限以下の JPEG にして `onFrame` に渡す。 カメラを使えなくても、会話(音声)は続ける。
 */
interface VideoStreamPort {
    fun start(onFrame: (ByteArray) -> Unit)

    fun stop()
}
