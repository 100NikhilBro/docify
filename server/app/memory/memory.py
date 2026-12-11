"""Chat history access, with ephemeral history for local sessionless tools."""

import asyncio
from typing import Optional

from app.vectorstore.supabase_client import insert_chat_message, list_chat_messages, requires_durable_chat


_local_history: dict[tuple, list[dict]] = {}
MAX_HISTORY = 5


async def add_message_async(
    role: str, content: str, user_id: str = "default_tenant", session_id: Optional[str] = None,
):
    if session_id and session_id != "default_session":
        await insert_chat_message(session_id, user_id, role, content)
    elif not requires_durable_chat():
        history = _local_history.setdefault((user_id, "default_session"), [])
        history.append({"role": role, "content": content})
        del history[:-MAX_HISTORY]


def add_message(role: str, content: str, user_id: str = "default_tenant", session_id: Optional[str] = None):
    """Write history for the synchronous legacy CLI helper."""
    asyncio.run(add_message_async(role, content, user_id, session_id))


async def get_history_async(user_id: str = "default_tenant", session_id: Optional[str] = None) -> list[dict]:
    if session_id and session_id != "default_session":
        messages = await list_chat_messages(session_id, user_id)
        return [{"role": row["role"], "content": row["content"]} for row in messages[-MAX_HISTORY:]]
    if requires_durable_chat():
        return []
    return _local_history.get((user_id, "default_session"), [])


def get_history(user_id: str = "default_tenant", session_id: Optional[str] = None) -> list[dict]:
    """Read history for the synchronous legacy CLI helper."""
    return asyncio.run(get_history_async(user_id, session_id))
