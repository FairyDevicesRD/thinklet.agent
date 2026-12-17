package ai.fd.thinklet.app.agent.domain.tool

import kotlin.coroutines.cancellation.CancellationException
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonObject

/** 登録されたツールの一覧と、名前での実行。例外とタイムアウトは、`ToolResult.Error` に変換する。 */
class ToolRegistry(val tools: List<AgentTool>) {
    private val byName: Map<String, AgentTool>

    init {
        val duplicates = tools.groupBy { it.name }.filterValues { it.size > 1 }.keys
        require(duplicates.isEmpty()) { "duplicate tool names: $duplicates" }
        byName = tools.associateBy { it.name }
    }

    /** 名前でツールを引く(通知音の判定など、実行の前に、ツールの性質を見るため)。登録が無ければ null。 */
    fun find(name: String): AgentTool? = byName[name]

    /** `fromRemote`: 他のデバイスのエージェントからの呼び出し(`tool_call.origin` 付き)。`remote` でないツールは、実行しない。 */
    suspend fun execute(
        name: String,
        args: JsonObject,
        timeoutMs: Long,
        fromRemote: Boolean = false,
    ): ToolResult {
        val tool = byName[name] ?: return ToolResult.Error("unknown tool: $name")
        if (fromRemote && !tool.remote)
            return ToolResult.Error("not callable from another device: $name")
        return try {
            withTimeout(timeoutMs) { tool.execute(args) }
        } catch (e: TimeoutCancellationException) {
            ToolResult.Error("timeout after ${timeoutMs}ms")
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            ToolResult.Error(e.message ?: e.javaClass.simpleName)
        }
    }
}
