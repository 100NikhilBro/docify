import os
import json
import hashlib
import tempfile
import threading
from pathlib import Path
from app.ingestion.artifacts import document_lock, pending_artifact
from typing import Optional, Dict, Any

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE_DIR = os.path.join(BASE_DIR, "data", "cache")

os.makedirs(CACHE_DIR, exist_ok=True)
MERKLE_CHUNK_SIZE = 1024 * 1024
_manifest_lock = threading.Lock()


def _get_manifest_path(user_id: str, cache_dir=None) -> str:
    user_cache_dir = os.path.join(cache_dir or CACHE_DIR, user_id)
    os.makedirs(user_cache_dir, exist_ok=True)
    return os.path.join(user_cache_dir, "manifest.json")


def _load_manifest(user_id: str, cache_dir=None) -> Dict[str, Any]:
    try:
        with open(_get_manifest_path(user_id, cache_dir), encoding="utf-8") as file:
            value = json.load(file)
            return value if isinstance(value, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save_manifest(manifest: Dict[str, Any], user_id: str, cache_dir=None):
    path = Path(_get_manifest_path(user_id, cache_dir))
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(manifest, file)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def fingerprint_blocks(blocks):
    """Return a legacy SHA-256 digest and an ordered, domain-separated Merkle root."""
    digest = hashlib.sha256()
    leaves = []
    for block in blocks:
        digest.update(block)
        leaf = hashlib.sha256(b"\x00")
        leaf.update(block)
        leaves.append(leaf.digest())
    if not leaves:
        leaves.append(hashlib.sha256(b"\x00").digest())
    # Promote an unpaired node unchanged. Duplicating it would make
    # A/B/C and A/B/C/C produce the same root for equal-sized leaves.
    while len(leaves) > 1:
        leaves = [
            hashlib.sha256(b"\x01" + leaves[index] + leaves[index + 1]).digest()
            if index + 1 < len(leaves) else leaves[index]
            for index in range(0, len(leaves), 2)
        ]
    return digest.hexdigest(), leaves[0].hex()


def fingerprint_file(source):
    with open(source, "rb") as file:
        return fingerprint_blocks(iter(lambda: file.read(MERKLE_CHUNK_SIZE), b""))


def fingerprint_bytes(data):
    view = memoryview(data)
    return fingerprint_blocks(view[index:index + MERKLE_CHUNK_SIZE] for index in range(0, len(view), MERKLE_CHUNK_SIZE))


def remember_indexed_document(data_dir, user_id, filename, source, parsed_path):
    """Register a completed local or restored revision for the current tenant."""
    from datetime import datetime, timezone

    file_hash, root = fingerprint_file(source)
    cache_dir = Path(data_dir) / "cache"
    entry = {
        "filename": filename,
        "parsed_path": str(parsed_path),
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "sha256": file_hash,
    }
    with _manifest_lock:
        manifest = _load_manifest(user_id, cache_dir)
        manifest[f"merkle-v1:{root}"] = entry
        _save_manifest(manifest, user_id, cache_dir)


def find_cached_document(data_dir, user_id, file_hash, merkle_root):
    """Reuse completed revisions with the same root and tenant-owned vectors."""
    from app.vectorstore.store import has_vectors_for_file

    data_dir = Path(data_dir)
    manifest = _load_manifest(user_id, data_dir / "cache")
    entry = manifest.get(f"merkle-v1:{merkle_root}") or manifest.get(file_hash)
    if not isinstance(entry, dict) or not entry.get("indexed_at"):
        return None
    if entry.get("sha256", file_hash) != file_hash:
        return None
    filename = entry.get("filename")
    if not isinstance(filename, str) or not filename or Path(filename).name != filename:
        return None
    from app.ingestion.artifacts import parsed_artifact

    with document_lock(user_id, filename):
        parsed = parsed_artifact(data_dir / "parsed" / user_id, filename)
        if parsed is None or not parsed.is_file():
            return None
        source = data_dir / "cleaned_pdfs" / user_id / filename
        try:
            if fingerprint_file(source) != (file_hash, merkle_root):
                return None
            chunks = json.loads(parsed.read_text(encoding="utf-8"))
            ids = [chunk["id"] for chunk in chunks]
            if has_vectors_for_file(user_id, filename, expected_ids=ids):
                return filename
        except (OSError, ValueError, TypeError, KeyError):
            return None
    return None


def compute_file_hash(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_bytes_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def get_cached_entry(file_hash: str, user_id: str = "default_tenant") -> Optional[Dict[str, Any]]:
    manifest = _load_manifest(user_id)
    return manifest.get(file_hash)


def set_cached_entry(file_hash: str, filename: str, parsed_path: str, user_id: str = "default_tenant"):
    with _manifest_lock:
        manifest = _load_manifest(user_id)
        manifest[file_hash] = {
            "filename": filename,
            "parsed_path": parsed_path,
            "indexed_at": None,
        }
        _save_manifest(manifest, user_id)


def mark_indexed(file_hash: str, user_id: str = "default_tenant"):
    with _manifest_lock:
        manifest = _load_manifest(user_id)
        entry = manifest.get(file_hash)
        if entry:
            from datetime import datetime
            entry["indexed_at"] = datetime.utcnow().isoformat()
            _save_manifest(manifest, user_id)


def is_cached(file_hash: str, user_id: str = "default_tenant") -> bool:
    """
    A cache hit requires:
    1) manifest entry
    2) parsed JSON on disk
    3) original file on disk
    4) at least one Qdrant vector for (user_id, source_file)
    """
    entry = get_cached_entry(file_hash, user_id)
    if not entry:
        return False
    parsed_path = entry.get("parsed_path", "")
    filename = entry.get("filename", "")
    pdf_path = (
        os.path.join(BASE_DIR, "data", "cleaned_pdfs", user_id, filename)
        if filename
        else ""
    )

    if not (entry.get("indexed_at") and filename and os.path.isfile(parsed_path)):
        return False
    if pending_artifact(os.path.join(BASE_DIR, "data", "parsed", user_id), filename).is_file():
        return False

    try:
        if compute_file_hash(pdf_path) != file_hash:
            return False
        from app.vectorstore.store import has_vectors_for_file

        if not has_vectors_for_file(user_id, filename):
            print(
                f"[cache] Manifest hit for '{filename}' but no Qdrant vectors; "
                f"treating as cache miss"
            )
            return False
    except Exception as e:
        print(f"[cache] Vector presence check failed ({e}); treating as cache miss")
        return False

    return True


def delete_cache_by_filename(filename: str, user_id: str = "default_tenant"):
    with _manifest_lock:
        manifest = _load_manifest(user_id)
        remaining = {key: entry for key, entry in manifest.items() if entry.get("filename") != filename}
        if len(remaining) != len(manifest):
            _save_manifest(remaining, user_id)
