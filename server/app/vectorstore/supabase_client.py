import os
import httpx
import uuid
import threading
from typing import Dict, List, Optional
from datetime import datetime, timedelta, timezone

from app.logging_utils import get_logger

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

logger = get_logger("docify.supabase")
CHAT_STORAGE_UNAVAILABLE = "Chat history storage is temporarily unavailable. Please try again."


class ChatStorageUnavailable(RuntimeError):
    """A chat read or write could not be completed durably."""


def requires_durable_chat() -> bool:
    return os.getenv("NODE_ENV", "").strip().lower() == "production"

# Local in-memory mock database for fallback
_local_db_lock = threading.Lock()
_local_documents: List[dict] = []
_local_sessions: List[dict] = []
_local_messages: List[dict] = []

def is_supabase_configured() -> bool:
    return bool(SUPABASE_URL and SUPABASE_URL.strip() and SUPABASE_KEY and SUPABASE_KEY.strip())

def _get_client_headers() -> dict:
    key = (SUPABASE_KEY or "").strip()
    headers = {"apikey": key, "Prefer": "return=representation"}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _use_remote_chat() -> bool:
    if is_supabase_configured():
        return True
    if requires_durable_chat() or SUPABASE_URL or SUPABASE_KEY:
        logger.error("chat.storage_missing_configuration")
        raise ChatStorageUnavailable(CHAT_STORAGE_UNAVAILABLE)
    return False


async def _chat_rows(method, table, *, params=None, payload=None):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.request(
                method, f"{SUPABASE_URL.strip().rstrip('/')}/rest/v1/{table}",
                headers=_get_client_headers(), params=params, json=payload,
            )
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError("Expected a list of database rows")
            return rows
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
        logger.error("chat.storage_failed method=%s table=%s error=%s",
                     method, table, type(error).__name__)
        raise ChatStorageUnavailable(CHAT_STORAGE_UNAVAILABLE) from error


def _expect_inserted_rows(rows, expected_count):
    if len(rows) != expected_count:
        logger.error("chat.storage_unconfirmed expected_rows=%s actual_rows=%s", expected_count, len(rows))
        raise ChatStorageUnavailable(CHAT_STORAGE_UNAVAILABLE)


# Local DB Helper Functions
def _insert_document_local(user_id: str, filename: str, parsed_path: str, pdf_hash: str) -> dict:
    with _local_db_lock:
        doc = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "filename": filename,
            "parsed_path": parsed_path,
            "pdf_hash": pdf_hash,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        _local_documents.append(doc)
        return doc

def _list_documents_local(user_id: str) -> List[dict]:
    with _local_db_lock:
        return [doc for doc in _local_documents if doc["user_id"] == user_id]

def _create_chat_session_local(user_id: str, title: str, filename: Optional[str] = None) -> dict:
    with _local_db_lock:
        session = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "title": title,
            "filename": filename,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        _local_sessions.append(session)
        return session

def _list_chat_sessions_local(user_id: str) -> List[dict]:
    with _local_db_lock:
        filtered = [s for s in _local_sessions if s["user_id"] == user_id]
        return sorted(filtered, key=lambda x: x["created_at"], reverse=True)

def _insert_chat_message_local(session_id: str, user_id: str, role: str, content: str) -> dict:
    with _local_db_lock:
        msg = {
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "user_id": user_id,
            "role": role,
            "content": content,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        _local_messages.append(msg)
        return msg

def _list_chat_messages_local(session_id: str, user_id: str) -> List[dict]:
    with _local_db_lock:
        filtered = [
            m for m in _local_messages
            if m["session_id"] == session_id and m["user_id"] == user_id
        ]
        return sorted(filtered, key=lambda x: x["created_at"])


# Public Database Access API
def _log_document_storage_error(error: Exception, operation: str):
    logger.warning("document.storage_failed operation=%s error=%s", operation, type(error).__name__)


async def insert_document(user_id: str, filename: str, parsed_path: str, pdf_hash: str) -> Optional[dict]:
    if not is_supabase_configured():
        return _insert_document_local(user_id, filename, parsed_path, pdf_hash)
    try:
        headers = _get_client_headers()
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{SUPABASE_URL}/rest/v1/user_documents",
                headers=headers,
                json={
                    "user_id": user_id,
                    "filename": filename,
                    "parsed_path": parsed_path,
                    "pdf_hash": pdf_hash
                }
            )
            resp.raise_for_status()
            data = resp.json()
            return data[0] if isinstance(data, list) and data else data
    except Exception as e:
        _log_document_storage_error(e, "inserting document")
        return _insert_document_local(user_id, filename, parsed_path, pdf_hash)

def insert_document_sync(user_id: str, filename: str, parsed_path: str, pdf_hash: str) -> Optional[dict]:
    if not is_supabase_configured():
        return _insert_document_local(user_id, filename, parsed_path, pdf_hash)
    try:
        headers = _get_client_headers()
        with httpx.Client() as client:
            resp = client.post(
                f"{SUPABASE_URL}/rest/v1/user_documents",
                headers=headers,
                json={
                    "user_id": user_id,
                    "filename": filename,
                    "parsed_path": parsed_path,
                    "pdf_hash": pdf_hash
                }
            )
            resp.raise_for_status()
            data = resp.json()
            return data[0] if isinstance(data, list) and data else data
    except Exception as e:
        _log_document_storage_error(e, "inserting document (sync)")
        return _insert_document_local(user_id, filename, parsed_path, pdf_hash)

async def list_documents(user_id: str) -> List[dict]:
    if not is_supabase_configured():
        return _list_documents_local(user_id)
    try:
        headers = _get_client_headers()
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{SUPABASE_URL}/rest/v1/user_documents?user_id=eq.{user_id}&select=*",
                headers=headers
            )
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        _log_document_storage_error(e, "listing documents")
        return _list_documents_local(user_id)

async def create_chat_session(user_id: str, title: str, filename: Optional[str] = None) -> dict:
    if not _use_remote_chat():
        return _create_chat_session_local(user_id, title, filename)
    rows = await _chat_rows("POST", "chat_sessions", payload={
        "user_id": user_id, "title": title, "filename": filename,
    })
    _expect_inserted_rows(rows, 1)
    return rows[0]


async def list_chat_sessions(user_id: str) -> List[dict]:
    if not _use_remote_chat():
        return _list_chat_sessions_local(user_id)
    return await _chat_rows("GET", "chat_sessions", params={
        "user_id": f"eq.{user_id}", "select": "*", "order": "created_at.desc",
    })


async def rename_chat_session(session_id: str, user_id: str, title: str) -> Optional[dict]:
    if not _use_remote_chat():
        with _local_db_lock:
            for session in _local_sessions:
                if session["id"] == session_id and session["user_id"] == user_id:
                    session["title"] = title
                    return session.copy()
        return None

    rows = await _chat_rows("PATCH", "chat_sessions", params={
        "id": f"eq.{session_id}", "user_id": f"eq.{user_id}",
    }, payload={"title": title})
    if not rows:
        return None
    _expect_inserted_rows(rows, 1)
    return rows[0]


async def chat_session_belongs_to(session_id: str, user_id: str) -> bool:
    if not _use_remote_chat():
        with _local_db_lock:
            return any(s["id"] == session_id and s["user_id"] == user_id for s in _local_sessions)

    rows = await _chat_rows("GET", "chat_sessions", params={
        "id": f"eq.{session_id}", "user_id": f"eq.{user_id}", "select": "id,user_id", "limit": "1",
    })
    return any(row.get("id") == session_id and row.get("user_id") == user_id for row in rows)


async def insert_chat_message(session_id: str, user_id: str, role: str, content: str) -> dict:
    if not _use_remote_chat():
        return _insert_chat_message_local(session_id, user_id, role, content)
    rows = await _chat_rows("POST", "chat_messages", payload={
        "session_id": session_id, "user_id": user_id, "role": role, "content": content,
    })
    _expect_inserted_rows(rows, 1)
    return rows[0]


async def insert_chat_turn(session_id: str, user_id: str, question: str, answer: str) -> None:
    """Write both messages in a single PostgREST transaction before acknowledging the turn."""
    if not _use_remote_chat():
        raise ChatStorageUnavailable(CHAT_STORAGE_UNAVAILABLE)
    now = datetime.now(timezone.utc)
    pair = [
        {
            "session_id": session_id, "user_id": user_id, "role": role, "content": content,
            "created_at": (now + timedelta(microseconds=index)).isoformat(),
        }
        for index, (role, content) in enumerate((("user", question), ("assistant", answer)))
    ]
    rows = await _chat_rows("POST", "chat_messages", payload=pair)
    _expect_inserted_rows(rows, 2)


async def list_chat_messages(session_id: str, user_id: str) -> List[dict]:
    if not _use_remote_chat():
        return _list_chat_messages_local(session_id, user_id)
    return await _chat_rows("GET", "chat_messages", params={
        "session_id": f"eq.{session_id}", "user_id": f"eq.{user_id}",
        "select": "*", "order": "created_at.asc",
    })


def _delete_document_local(user_id: str, filename: str) -> None:
    global _local_documents
    with _local_db_lock:
        _local_documents = [
            d for d in _local_documents
            if not (d["user_id"] == user_id and d["filename"] == filename)
        ]


def _delete_chat_sessions_by_file_local(user_id: str, filename: str) -> None:
    global _local_sessions, _local_messages
    with _local_db_lock:
        session_ids = [
            s["id"] for s in _local_sessions
            if s["user_id"] == user_id and s.get("filename") == filename
        ]
        if session_ids:
            _local_sessions = [
                s for s in _local_sessions
                if s["id"] not in session_ids
            ]
            _local_messages = [
                m for m in _local_messages
                if m["session_id"] not in session_ids
            ]


async def delete_document(user_id: str, filename: str) -> bool:
    if not is_supabase_configured():
        _delete_document_local(user_id, filename)
        return True
    try:
        headers = _get_client_headers()
        async with httpx.AsyncClient() as client:
            resp = await client.delete(
                f"{SUPABASE_URL}/rest/v1/user_documents?user_id=eq.{user_id}&filename=eq.{filename}",
                headers=headers
            )
            resp.raise_for_status()
            return True
    except Exception as e:
        _log_document_storage_error(e, "deleting document")
        _delete_document_local(user_id, filename)
        return False


async def delete_chat_sessions_by_file(user_id: str, filename: str) -> bool:
    if not _use_remote_chat():
        _delete_chat_sessions_by_file_local(user_id, filename)
        return True
    try:
        headers = _get_client_headers()
        async with httpx.AsyncClient() as client:
            # 1. Retrieve IDs of sessions to delete
            resp = await client.get(
                f"{SUPABASE_URL}/rest/v1/chat_sessions?user_id=eq.{user_id}&filename=eq.{filename}&select=id",
                headers=headers
            )
            resp.raise_for_status()
            sessions = resp.json()
            session_ids = [s["id"] for s in sessions]
            
            if session_ids:
                # 2. Delete messages first
                ids_str = ",".join(session_ids)
                messages_response = await client.delete(
                    f"{SUPABASE_URL}/rest/v1/chat_messages",
                    params={"session_id": f"in.({ids_str})", "user_id": f"eq.{user_id}"},
                    headers=headers
                )
                messages_response.raise_for_status()
                # 3. Delete sessions
                sessions_response = await client.delete(
                    f"{SUPABASE_URL}/rest/v1/chat_sessions?user_id=eq.{user_id}&filename=eq.{filename}",
                    headers=headers
                )
                sessions_response.raise_for_status()
            return True
    except Exception as e:
        logger.error("chat.storage_failed operation=delete_by_file error=%s", type(e).__name__)
        raise ChatStorageUnavailable(CHAT_STORAGE_UNAVAILABLE) from e

