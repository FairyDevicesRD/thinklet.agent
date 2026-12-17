package ai.fd.thinklet.app.agent.ui.demo

import ai.fd.thinklet.app.agent.domain.demo.ConfigSummary
import ai.fd.thinklet.app.agent.domain.demo.DemoState
import ai.fd.thinklet.app.agent.domain.demo.DemoStatus
import ai.fd.thinklet.app.agent.domain.demo.DemoText
import ai.fd.thinklet.app.agent.domain.demo.FrameImage
import ai.fd.thinklet.app.agent.domain.model.ConversationState
import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * デモ表示(scrcpy で、観客に見せる画面)。 配色は、すべて明示する(テーマの暗い・明るいに依存しない)。大きな文字・高コントラスト。 縦 1080x1920(360dp
 * 幅)に収まるレイアウト。画面がなくても、動作は成立する(付加情報)。
 */
@Composable
fun DemoScreen(
    state: ConversationState,
    demo: DemoState,
    config: ConfigSummary,
    configError: String? = null,
) {
    val status = DemoStatus.of(state)
    Column(
        modifier = Modifier.fillMaxSize().background(Palette.Background).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        StatusBanner(status)
        Subtitle(label = "あなた", text = demo.userText, color = Palette.UserText)
        Subtitle(label = "エージェント", text = demo.agentText, color = Palette.AgentText)
        FramePreview(demo.frame)
        ToolLog(demo)
        Spacer(Modifier.weight(1f))
        Footer(config, configError)
    }
}

@Composable
private fun StatusBanner(status: DemoStatus) {
    val (background, foreground) = Palette.of(status.tone)
    Box(
        modifier =
            Modifier.fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(background)
                .padding(vertical = 12.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(status.label, color = foreground, fontSize = 40.sp, fontWeight = FontWeight.Bold)
    }
}

@Composable
private fun Subtitle(label: String, text: String, color: Color) {
    Column(Modifier.fillMaxWidth()) {
        Text(label, color = Palette.Label, fontSize = 14.sp)
        Text(
            text = DemoText.tail(text, SUBTITLE_MAX_CHARS).ifEmpty { "—" },
            color = if (text.isEmpty()) Palette.Label else color,
            fontSize = 22.sp,
            fontWeight = FontWeight.Medium,
            maxLines = 2,
        )
    }
}

/** AI に送った最新のフレーム(約 1fps で更新)。待機中(カメラが動いていないとき)は、出さない。 */
@Composable
private fun FramePreview(frame: FrameImage?) {
    val bitmap: ImageBitmap? by
        produceState<ImageBitmap?>(initialValue = null, key1 = frame?.sequence) {
            value = frame?.let { withContext(Dispatchers.Default) { decode(it.bytes) } }
        }
    Column(Modifier.fillMaxWidth()) {
        Text("AIの視点", color = Palette.Label, fontSize = 14.sp)
        val image = bitmap
        if (frame != null && image != null) {
            Image(
                bitmap = image,
                contentDescription = "AIに送った映像",
                contentScale = ContentScale.Fit,
                modifier =
                    Modifier.fillMaxWidth()
                        .height(150.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color.Black),
            )
        } else {
            Text("（カメラは止まっています）", color = Palette.Label, fontSize = 16.sp)
        }
    }
}

@Composable
private fun ToolLog(demo: DemoState) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text("ツール", color = Palette.Label, fontSize = 14.sp)
        if (demo.toolLog.isEmpty()) {
            Text("—", color = Palette.Label, fontSize = 18.sp)
        }
        demo.toolLog.take(TOOL_LOG_ROWS).forEach { entry ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(10.dp)
                        .clip(RoundedCornerShape(5.dp))
                        .background(if (entry.ok) Palette.Ok else Palette.Failure)
                )
                Spacer(Modifier.size(8.dp))
                Text(
                    entry.text,
                    color = Palette.ToolText,
                    fontSize = 16.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun Footer(config: ConfigSummary, configError: String?) {
    Column(Modifier.fillMaxWidth()) {
        // 設定ファイル(agent_config.json)が使えなかったとき。直前の設定のまま動いている
        if (configError != null) {
            Text(
                "設定ファイルを無視しました: $configError",
                color = Palette.Failure,
                fontSize = 12.sp,
                maxLines = 2,
            )
        }
        Text("サーバー: ${config.serverUrl}", color = Palette.Label, fontSize = 12.sp)
        Text(
            "デバイス: ${config.deviceId}　トークン: ${config.tokenMasked}",
            color = Palette.Label,
            fontSize = 12.sp,
        )
    }
}

/** 1080x1920(360dp 幅)の縦画面に収める数。字幕は2行(約 30 文字)、ツールログは3件。 */
private const val SUBTITLE_MAX_CHARS = 28
private const val TOOL_LOG_ROWS = 3

private fun decode(jpeg: ByteArray): ImageBitmap? =
    BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size)?.asImageBitmap()

/** デモ表示の配色(明示)。背景は暗く、文字は明るい高コントラスト。 */
private object Palette {
    val Background = Color(0xFF0B0F14)
    val Label = Color(0xFF8FA3B5)
    val UserText = Color(0xFFFFFFFF)
    val AgentText = Color(0xFF7FDBFF)
    val ToolText = Color(0xFFE6EDF3)
    val Ok = Color(0xFF3DDC84)
    val Failure = Color(0xFFFF5252)

    /** 状態の背景色と、その上の文字色。 */
    fun of(tone: DemoStatus.Tone): Pair<Color, Color> =
        when (tone) {
            DemoStatus.Tone.Idle -> Color(0xFF1565C0) to Color.White
            DemoStatus.Tone.Pending -> Color(0xFF546E7A) to Color.White
            DemoStatus.Tone.Listening -> Color(0xFF2E7D32) to Color.White
            DemoStatus.Tone.Thinking -> Color(0xFFFFC107) to Color.Black
            DemoStatus.Tone.Speaking -> Color(0xFFEF6C00) to Color.White
            DemoStatus.Tone.Error -> Color(0xFFC62828) to Color.White
        }
}
