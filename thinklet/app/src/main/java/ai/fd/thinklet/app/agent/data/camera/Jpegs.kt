package ai.fd.thinklet.app.agent.data.camera

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import java.io.ByteArrayOutputStream

/** ビットマップを、向きを補正し、長辺の上限まで縮小して、JPEG にする。 */
object Jpegs {
    fun encode(source: Bitmap, rotationDegrees: Int, maxEdge: Int, quality: Int): ByteArray {
        val upright =
            if (rotationDegrees % 360 == 0) {
                source
            } else {
                Bitmap.createBitmap(
                    source,
                    0,
                    0,
                    source.width,
                    source.height,
                    Matrix().apply { postRotate(rotationDegrees.toFloat()) },
                    true,
                )
            }
        val size = ImageSizing.fit(upright.width, upright.height, maxEdge)
        val scaled =
            if (size.width == upright.width && size.height == upright.height) {
                upright
            } else {
                Bitmap.createScaledBitmap(upright, size.width, size.height, true)
            }
        return ByteArrayOutputStream().use { out ->
            scaled.compress(Bitmap.CompressFormat.JPEG, quality, out)
            out.toByteArray()
        }
    }

    fun fromJpeg(bytes: ByteArray, rotationDegrees: Int, maxEdge: Int, quality: Int): ByteArray {
        val bitmap =
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                ?: error("could not decode the captured image")
        return encode(bitmap, rotationDegrees, maxEdge, quality)
    }
}
