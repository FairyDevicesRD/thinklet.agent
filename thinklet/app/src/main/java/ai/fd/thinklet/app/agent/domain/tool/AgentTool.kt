package ai.fd.thinklet.app.agent.domain.tool

import kotlinx.serialization.json.JsonObject

sealed interface ToolResult {
    data class Ok(val result: JsonObject) : ToolResult

    data class Error(val message: String) : ToolResult
}

/** サーバーの Gemini から呼ばれる、端末操作のツール。 */
interface AgentTool {
    val name: String
    val description: String

    /** 他のデバイスのエージェントから呼べるか(`protocol/01-protocol.md` §7。`hello.tools[].remote`)。 */
    val remote: Boolean

    /**
     * カメラを使うツール(撮影、録画)か。他のデバイスからの呼び出しでも、装着者に気づかれずに撮影が始まらないよう、 短い通知音を鳴らす。カメラ LED は、カメラの使用状況に従って点灯する。
     */
    val usesCamera: Boolean
        get() = false

    /** 引数の JSON Schema(Gemini の function declaration に、そのまま渡せる範囲)。 */
    val parametersSchema: JsonObject

    suspend fun execute(args: JsonObject): ToolResult
}
