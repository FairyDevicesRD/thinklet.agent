package ai.fd.thinklet.app.agent.data.camera

import ai.fd.thinklet.app.agent.data.ws.VideoLimits

/** `hello.ack.video` の上限(fps、長辺、JPEG の品質)。接続のたびに更新される。 */
class VideoSettings {
    @Volatile
    var limits: VideoLimits = DEFAULT
        private set

    /** サーバーが `video` を返さないとき(null)は、既定値のまま。 */
    fun update(video: VideoLimits?) {
        if (video != null) limits = video
    }

    /** ストリームのJPEGの長辺の上限(`hello.ack.video.max_edge` と、カメラの上限の小さい方)。 */
    val streamMaxEdge: Int
        get() = ImageSizing.limit(limits.maxEdge, CAMERA_MAX_EDGE)

    /** スナップショットの長辺の上限(`hello.ack.video.snapshot_max_edge` と、カメラの上限の小さい方)。 */
    val snapshotMaxEdge: Int
        get() = ImageSizing.limit(limits.snapshotMaxEdge, CAMERA_MAX_EDGE)

    companion object {
        /** `hello.capabilities.camera.max_edge` として宣言する値。 */
        const val CAMERA_MAX_EDGE = 1280

        /** `fps` が無いときの、ストリームの既定(低fps)。 */
        const val DEFAULT_FPS = 1

        private val DEFAULT =
            VideoLimits(fps = DEFAULT_FPS, maxEdge = 640, snapshotMaxEdge = 1280, jpegQuality = 70)
    }
}
