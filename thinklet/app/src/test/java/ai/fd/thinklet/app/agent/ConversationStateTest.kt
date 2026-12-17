package ai.fd.thinklet.app.agent

import ai.fd.thinklet.app.agent.domain.model.ConversationState
import org.junit.Assert.assertEquals
import org.junit.Test

class ConversationStateTest {
    @Test
    fun `状態は設計書の6つ`() {
        assertEquals(6, ConversationState.entries.size)
    }
}
