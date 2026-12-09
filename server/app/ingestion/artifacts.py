"""Resolve document artifacts while reading older stem-keyed data safely."""

import json
import os
import threading
from pathlib import Path


ARTIFACT_NAMESPACE = ".by-filename"
_document_locks = tuple(threading.Lock() for _ in range(64))


def document_lock(user_id: str, filename: str):
    """Serialize mutations of a tenant's document in the API process."""
    return _document_locks[hash((user_id, os.path.normcase(filename))) % len(_document_locks)]


def parsed_artifact(directory, filename):
    directory = Path(directory)
    if pending_artifact(directory, filename).is_file():
        return None
    current = directory / ARTIFACT_NAMESPACE / f"{filename}.json"
    if current.is_file():
        return current
    return legacy_parsed_artifact(directory, filename) or current


def pending_artifact(directory, filename):
    return Path(directory) / ARTIFACT_NAMESPACE / f"{filename}.pending"


def legacy_parsed_artifact(directory, filename):
    directory = Path(directory)
    legacy = directory / f"{Path(filename).stem}.json"
    try:
        with legacy.open(encoding="utf-8") as file:
            chunks = json.load(file)
    except (OSError, ValueError):
        return None
    if isinstance(chunks, list) and chunks and all(
        isinstance(chunk, dict) and chunk.get("source_file") == filename for chunk in chunks
    ):
        return legacy
    return None
