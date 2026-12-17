"""Streaming sha256 and the `artifact verify` checks (contract 6.1)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

CHUNK = 1024 * 1024
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")


def sha256_file(path: Path) -> tuple[str, int]:
    """(lowercase hex digest, size in bytes), read in chunks; nothing is copied."""
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def local_path(uri: str, root: Path) -> Path | None:
    """The filesystem path a `uri` names, or None for a remote/other scheme.

    A relative path is joined to the workspace `root`; `file:` URIs are decoded.
    No confinement happens here (see `serve.py` for the web routes).
    """
    if not uri or "\0" in uri:
        return None
    if _SCHEME.match(uri):
        if uri[:5].lower() != "file:":
            return None
        parsed = urlparse(uri)
        if parsed.netloc not in ("", "localhost"):
            return None
        text = unquote(parsed.path)
        if not text or "\0" in text:
            return None
    else:
        text = uri
    path = Path(text)
    return path if path.is_absolute() else root / path


def verify_artifact(row: Mapping[str, Any], root: Path) -> dict[str, Any]:
    """One `artifact verify` entry.

    Status is `ok | missing | changed | no-hash | remote | unsupported`.

    `changed` means the size or the digest differs from what was recorded; its
    `reason` says which. Read-only.
    """
    uri = str(row["uri"])
    entry: dict[str, Any] = {"id": row["id"], "kind": row["kind"], "uri": uri}
    if uri.lower().startswith(("http://", "https://")):
        return {**entry, "status": "remote"}
    path = local_path(uri, root)
    if path is None:
        return {**entry, "status": "unsupported"}
    try:
        if path.is_dir():
            return {**entry, "status": "unsupported"}
        if not path.is_file():
            return {**entry, "status": "missing"}
        size = path.stat().st_size
    except OSError:
        return {**entry, "status": "missing"}
    recorded_size = row.get("size_bytes")
    recorded_sha = row.get("sha256")
    if recorded_size is not None and recorded_size != size:
        return {**entry, "status": "changed", "reason": "size"}
    if not recorded_sha:
        return {**entry, "status": "no-hash"}
    try:
        actual, _ = sha256_file(path)
    except OSError:
        return {**entry, "status": "missing"}
    if actual != str(recorded_sha).lower():
        return {**entry, "status": "changed", "reason": "digest"}
    return {**entry, "status": "ok"}
