package ai.fd.thinklet.app.agent.domain.model

/** クライアントの状態。 */
enum class ConversationState {
    Disconnected,
    Standby,
    Connecting,
    Listening,
    Thinking,
    Speaking;

    /** マイクとカメラを動かす状態(`Connecting` は、`conversation.started` を待つあいだなので含めない)。 */
    val inConversation: Boolean
        get() = this == Listening || this == Thinking || this == Speaking
}
