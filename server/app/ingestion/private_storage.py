"""Store completed document revisions in a private Supabase bucket."""

import hashlib
import json
import os
import shutil
import tempfile
import threading
from base64 import urlsafe_b64decode, urlsafe_b64encode
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

import httpx

from app.api.paths import resolve_under_user_dir, sanitize_filename
from app.ingestion.artifacts import ARTIFACT_NAMESPACE, document_lock
from app.ingestion.cache import remember_indexed_document
from app.vectorstore import supabase_client

MAX_ARCHIVE_BYTES = 50_000_000
MAX_RESTORED_BYTES = 256_000_000
_tenant_locks = tuple(threading.Lock() for _ in range(64))
_hydrated = set()


class DocumentStorageUnavailable(RuntimeError):
    """A durable document operation could not be completed."""


def enabled():
    return bool(os.getenv("SUPABASE_DOCUMENT_BUCKET", "").strip())


def _prefix(user_id):
    return hashlib.sha256(user_id.encode()).hexdigest()


def _archive_name(filename):
    return urlsafe_b64encode(filename.encode()).decode().rstrip("=") + ".zip"


def _filename(name):
    if not name.endswith(".zip"):
        raise ValueError("Invalid archive name")
    encoded = name[:-4]
    filename = urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    if sanitize_filename(filename) != filename or _archive_name(filename) != name:
        raise ValueError("Invalid archived filename")
    return filename


def _paths(data_dir, user_id, filename):
    return {
        "original": Path(resolve_under_user_dir(data_dir / "cleaned_pdfs", user_id, filename=filename)),
        "chunks.json": Path(resolve_under_user_dir(data_dir / "parsed", user_id, ARTIFACT_NAMESPACE, filename=filename + ".json")),
        "images": Path(resolve_under_user_dir(data_dir / "images", user_id, ARTIFACT_NAMESPACE, filename=filename)),
        "renders": Path(resolve_under_user_dir(data_dir / "page_renders", user_id, ARTIFACT_NAMESPACE, filename=filename)),
    }


def _client():
    if not supabase_client.is_supabase_configured():
        raise DocumentStorageUnavailable("Document storage is not configured.")
    url = supabase_client.SUPABASE_URL.strip().rstrip("/") + "/storage/v1/"
    return httpx.Client(base_url=url, headers=supabase_client._get_client_headers(), timeout=30)


def _object_path(user_id, filename):
    bucket = os.environ["SUPABASE_DOCUMENT_BUCKET"].strip()
    return f"object/{bucket}/{_prefix(user_id)}/{_archive_name(filename)}"


def publish(data_dir, user_id, filename):
    if not enabled():
        return
    paths = _paths(data_dir, user_id, filename)
    try:
        chunks = json.loads(paths["chunks.json"].read_text(encoding="utf-8"))
        files = {
            "images": {Path(image).name for chunk in chunks for image in chunk.get("images", [])},
            "renders": {Path(chunk["page_render"]).name for chunk in chunks if chunk.get("page_render")},
        }
        with tempfile.TemporaryFile() as bundle:
            with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as archive:
                archive.write(paths["original"], "original")
                archive.write(paths["chunks.json"], "chunks.json")
                for directory, names in files.items():
                    for name in names:
                        file = paths[directory] / name
                        if file.is_file() and not file.is_symlink():
                            archive.write(file, f"{directory}/{file.name}")
                if sum(member.file_size for member in archive.infolist()) > MAX_RESTORED_BYTES:
                    raise DocumentStorageUnavailable("Processed document exceeds the storage size limit.")
            size = bundle.tell()
            if size > MAX_ARCHIVE_BYTES:
                raise DocumentStorageUnavailable("Processed document exceeds the storage size limit.")
            bundle.seek(0)
            with _client() as client:
                client.post(
                    _object_path(user_id, filename),
                    content=iter(lambda: bundle.read(1024 * 1024), b""),
                    headers={"Content-Type": "application/zip", "Content-Length": str(size), "x-upsert": "true"},
                ).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError) as error:
        raise DocumentStorageUnavailable("Document could not be saved to durable storage.") from error


def delete(user_id, filename):
    if not enabled():
        return
    bucket = os.environ["SUPABASE_DOCUMENT_BUCKET"].strip()
    try:
        with _client() as client:
            client.request("DELETE", f"object/{bucket}", json={
                "prefixes": [f"{_prefix(user_id)}/{_archive_name(filename)}"],
            }).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise DocumentStorageUnavailable("Document could not be removed from durable storage.") from error


def _restore(data_dir, user_id, filename, bundle):
    paths = _paths(data_dir, user_id, filename)
    with ZipFile(bundle) as archive, tempfile.TemporaryDirectory(dir=data_dir) as tmp:
        tmp = Path(tmp)
        members = archive.infolist()
        if sum(member.file_size for member in members) > MAX_RESTORED_BYTES:
            raise ValueError("Document archive is too large")
        names = {member.filename for member in members}
        if len(names) != len(members) or not {"original", "chunks.json"} <= names:
            raise ValueError("Invalid document archive")
        for member in members:
            name = member.filename
            parts = PurePosixPath(name).parts
            if name not in {"original", "chunks.json"} and (
                len(parts) != 2 or parts[0] not in {"images", "renders"}
                or sanitize_filename(parts[1]) != parts[1] or name != "/".join(parts)
            ):
                raise ValueError("Unexpected document artifact")
            target = tmp / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)

        chunks_path = tmp / "chunks.json"
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        if not isinstance(chunks, list) or not chunks or any(
            not isinstance(chunk, dict) or chunk.get("source_file") != filename for chunk in chunks
        ):
            raise ValueError("Invalid parsed document")
        for chunk in chunks:
            image_names = [PurePosixPath(image.replace("\\", "/")).name for image in chunk.get("images", [])]
            chunk["images"] = [
                str(paths["images"] / name) for name in image_names if f"images/{name}" in names
            ]
            render = PurePosixPath((chunk.get("page_render") or "").replace("\\", "/")).name
            chunk["page_render"] = str(paths["renders"] / render) if f"renders/{render}" in names else None
        chunks_path.write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")

        for name in ("images", "renders", "chunks.json", "original"):
            source, target = tmp / name, paths[name]
            if source.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                for file in source.iterdir():
                    os.replace(file, target / file.name)
            elif source.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(source, target)


def hydrate(data_dir, user_id):
    """Restore the tenant's completed documents once per backend process."""
    if not enabled():
        return
    data_dir = Path(data_dir)
    cache_key = (data_dir, user_id)
    with _tenant_locks[hash(cache_key) % len(_tenant_locks)]:
        if cache_key in _hydrated:
            return
        data_dir.mkdir(parents=True, exist_ok=True)
        bucket = os.environ["SUPABASE_DOCUMENT_BUCKET"].strip()
        try:
            with _client() as client:
                offset = 0
                while True:
                    response = client.post(f"object/list/{bucket}", json={
                        "prefix": _prefix(user_id) + "/", "limit": 100, "offset": offset,
                        "sortBy": {"column": "name", "order": "asc"},
                    })
                    response.raise_for_status()
                    objects = response.json()
                    if not isinstance(objects, list):
                        raise ValueError("Invalid document listing")
                    for item in objects:
                        filename = _filename(item["name"])
                        with document_lock(user_id, filename), tempfile.TemporaryFile() as bundle:
                            with client.stream("GET", _object_path(user_id, filename)) as download:
                                download.raise_for_status()
                                for block in download.iter_bytes():
                                    bundle.write(block)
                                    if bundle.tell() > MAX_ARCHIVE_BYTES:
                                        raise ValueError("Document archive is too large")
                            bundle.seek(0)
                            _restore(data_dir, user_id, filename, bundle)
                            paths = _paths(data_dir, user_id, filename)
                            try:
                                remember_indexed_document(
                                    data_dir, user_id, filename, paths["original"], paths["chunks.json"],
                                )
                            except OSError as error:
                                print(f"[cache] Could not register restored document: {error}")
                    if len(objects) < 100:
                        break
                    offset += len(objects)
        except (httpx.HTTPError, httpx.InvalidURL, OSError, ValueError, BadZipFile, KeyError, TypeError) as error:
            raise DocumentStorageUnavailable("Could not restore documents from durable storage.") from error
        _hydrated.add(cache_key)
