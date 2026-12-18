"""Vector ranking behind semantic search: exact, plus an optional ANN file.

Nothing here knows about notes or configuration. The vectors are the unit-length
little-endian float32 blobs of `semantic.sqlite`, each addressed by the `rowid`
of its `embeddings` row (stable across incremental builds, never reused for a
changed chunk), so a score is always a dot product.

- **Exact** (always available): the matrix is read once per index file
  (`cached_exact` keys it on path, inode, size and mtime, so a rebuilt file is
  read again and nothing else is) and ranked with one matrix-vector product
  (numpy), else a pure-Python loop.
- **ANN** (optional, `pip install 'expnote[semantic-ann]'`, i.e. usearch): an
  HNSW graph of float16 vectors in `semantic.<build id>.ann`, beside the exact
  file. It is a derived artifact: rebuilt or updated by `index semantic build`,
  opened memory-mapped (a fresh CLI process answers without reading the
  vectors), ignored when its build id is not the one of `semantic.sqlite`, and
  never part of a backup. Without the package, or below `ann_min_chunks`, the
  exact path answers.
"""

from __future__ import annotations

import array
import contextlib
import math
import operator
import sqlite3
import sys
from pathlib import Path

CANDIDATES = 1000  # ranked rows handed to the live-source resolution
ANN_MIN_CHUNKS = 20_000
ANN_CHURN = 0.25  # more removed+added than this share: rebuild the graph
ANN_BATCH = 4096
_CACHE: dict[tuple, ExactStore] = {}


def numpy_module():
    try:
        import numpy
    except ImportError:
        return None
    return numpy


def usearch_module():
    try:
        import usearch.index
    except ImportError:
        return None
    return usearch.index


def exact_backend() -> str:
    return "numpy" if numpy_module() is not None else "python"


def ann_backend() -> str | None:
    return "usearch" if usearch_module() is not None else None


def _sumprod(a, b) -> float:
    fast = getattr(math, "sumprod", None)
    return fast(a, b) if fast else sum(map(operator.mul, a, b))


def unpack(blob: bytes) -> array.array:
    data = array.array("f")
    data.frombytes(blob)
    if sys.byteorder == "big":
        data.byteswap()
    return data


# ---- exact ------------------------------------------------------------------------


class ExactStore:
    """Every vector of one index file, in memory: `(rowids, ns codes, matrix)`."""

    def __init__(self, dims: int, rowids, namespaces: list[str], codes, matrix):
        self.dims = dims
        self.rowids = rowids
        self.namespaces = namespaces
        self.codes = codes
        self.matrix = matrix  # numpy (n, dims) float32, or a list of blobs

    def __len__(self) -> int:
        return len(self.rowids)

    @property
    def backend(self) -> str:
        return "numpy" if numpy_module() is not None else "python"

    def top(
        self, query: bytes, allowed: set[str], fetch: int = CANDIDATES
    ) -> list[tuple[float, int]]:
        """`(score, rowid)` of at least the best `fetch` rows of the namespaces
        `allowed` (more only for ties at the cut); unordered."""
        wanted = {i for i, name in enumerate(self.namespaces) if name in allowed}
        if not wanted or not len(self):
            return []
        np = numpy_module()
        if np is not None and not isinstance(self.matrix, list):
            scores = self.matrix @ np.frombuffer(query, dtype="<f4")
            if len(wanted) < len(self.namespaces):
                keep = np.isin(self.codes, list(wanted))
                index = np.nonzero(keep)[0]
                scores = scores[index]
            else:
                index = None
            if len(scores) > fetch:
                cut = np.partition(scores, len(scores) - fetch)[len(scores) - fetch]
                chosen = np.nonzero(scores >= cut)[0]
            else:
                chosen = np.arange(len(scores))
            rows = chosen if index is None else index[chosen]
            return list(
                zip(scores[chosen].tolist(), self.rowids[rows].tolist(), strict=True)
            )
        q = unpack(query)
        pairs = [
            (_sumprod(q, unpack(blob)), int(rowid))
            for blob, rowid, code in zip(
                self.matrix, self.rowids, self.codes, strict=True
            )
            if code in wanted
        ]
        if len(pairs) > fetch:
            cut = sorted((p[0] for p in pairs), reverse=True)[fetch - 1]
            pairs = [p for p in pairs if p[0] >= cut]
        return pairs


def load_exact(
    conn: sqlite3.Connection, dims: int, only: frozenset[str] | None = None
) -> ExactStore:
    """Read the vectors of an open `semantic.sqlite` (rows of another width are
    skipped: they cannot be scored), all or only the namespaces `only`."""
    np = numpy_module()
    width = dims * 4
    where, params = "length(vector) = ?", [width]
    if only is not None:
        where += f" AND ns IN ({','.join('?' * len(only))})"
        params += sorted(only)
    count = conn.execute(
        f"SELECT COUNT(*) FROM embeddings WHERE {where}", params
    ).fetchone()[0]
    seen: dict[str, int] = {}
    rows = conn.execute(
        f"SELECT rowid, ns, vector FROM embeddings WHERE {where} ORDER BY rowid",
        params,
    )
    if np is None:
        rowids, codes, blobs = [], [], []
        for rowid, ns, blob in rows:
            rowids.append(rowid)
            codes.append(seen.setdefault(ns, len(seen)))
            blobs.append(bytes(blob))
        return ExactStore(dims, rowids, list(seen), codes, blobs)
    matrix = np.empty((count, dims), dtype="<f4")
    rowids = np.empty(count, dtype=np.int64)
    codes = np.empty(count, dtype=np.int32)
    position = 0
    for rowid, ns, blob in rows:
        matrix[position] = np.frombuffer(blob, dtype="<f4")
        rowids[position] = rowid
        codes[position] = seen.setdefault(ns, len(seen))
        position += 1
    return ExactStore(
        dims, rowids[:position], list(seen), codes[:position], matrix[:position]
    )


def cached_exact(
    path: Path, dims: int, open_conn, only: frozenset[str] | None = None
) -> ExactStore:
    """The store of `path` (all of it, or the namespaces `only`), read once per
    file version; the last store read is the one kept."""
    stat = path.stat()
    key = (str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns, dims, only)
    store = _CACHE.get(key)
    if store is None:
        _CACHE.clear()
        conn = open_conn(path)
        try:
            store = load_exact(conn, dims, only)
        finally:
            conn.close()
        _CACHE[key] = store
    return store


def drop_cache() -> None:
    _CACHE.clear()


# ---- ANN --------------------------------------------------------------------------


def ann_name(db_path: Path, build_id: str) -> Path:
    return db_path.with_name(f"{db_path.stem}.{build_id}.ann")


def ann_files(db_path: Path) -> list[Path]:
    return sorted(db_path.parent.glob(f"{db_path.stem}.*.ann*"))


def remove_ann(db_path: Path, keep: Path | None = None) -> None:
    for path in ann_files(db_path):
        if keep is None or path != keep:
            with contextlib.suppress(OSError):
                path.unlink()


def _new_index(module, dims: int):
    return module.Index(
        ndim=dims, metric="ip", dtype="f16", connectivity=16,
        expansion_add=128, expansion_search=64,
    )  # fmt: skip


def _add_rows(index, np, rows, dims: int) -> None:
    keys, vecs = [], []

    def flush():
        if keys:
            index.add(
                np.array(keys, dtype=np.uint64),
                np.frombuffer(b"".join(vecs), dtype="<f4").reshape(len(keys), dims),
            )
            keys.clear()
            vecs.clear()

    for rowid, blob in rows:
        keys.append(rowid)
        vecs.append(bytes(blob))
        if len(keys) >= ANN_BATCH:
            flush()
    flush()


def build_ann(
    target: Path,
    conn: sqlite3.Connection,
    dims: int,
    *,
    old: Path | None = None,
    removed: list[int] = (),
    added: list[int] = (),
) -> str:
    """Write the graph of the rows of `conn` to `target`; returns "full" or
    "incremental". With `old` (the previous graph) only `removed` and `added`
    rowids are applied, unless that is more than `ANN_CHURN` of the rows."""
    module, np = usearch_module(), numpy_module()
    if module is None or np is None:
        raise RuntimeError("usearch and numpy are needed for the ANN file")
    total = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    index = None
    if (
        old is not None
        and old.is_file()
        and len(removed) + len(added) <= ANN_CHURN * max(total, 1)
    ):
        try:
            index = module.Index.restore(str(old))
        except Exception:  # noqa: BLE001  (unreadable file: start again)
            index = None
        if index is not None and (index.ndim != dims or len(index) < len(removed)):
            index = None
    if index is not None:
        if len(removed):
            index.remove(np.array(list(removed), dtype=np.uint64))
        wanted = sorted(added)
        for start in range(0, len(wanted), 500):
            marks = ",".join("?" * len(wanted[start : start + 500]))
            _add_rows(
                index, np,
                conn.execute(
                    f"SELECT rowid, vector FROM embeddings WHERE rowid IN ({marks})",
                    wanted[start : start + 500],
                ),
                dims,
            )  # fmt: skip
        mode = "incremental"
    else:
        index = _new_index(module, dims)
        _add_rows(
            index, np,
            conn.execute(
                "SELECT rowid, vector FROM embeddings WHERE length(vector) = ? "
                "ORDER BY rowid",
                (dims * 4,),
            ),
            dims,
        )  # fmt: skip
        mode = "full"
    index.save(str(target))
    return mode


class AnnIndex:
    """A memory-mapped graph; `search` is `(score, rowid)` best first."""

    def __init__(self, path: Path, dims: int):
        module = usearch_module()
        if module is None:
            raise RuntimeError("usearch is not installed")
        self.index = module.Index.restore(str(path), view=True)
        if self.index is None or self.index.ndim != dims:
            raise RuntimeError("the ANN file does not match the index")
        self.dims = dims

    def __len__(self) -> int:
        return len(self.index)

    def search(self, query: bytes, count: int) -> list[tuple[float, int]]:
        np = numpy_module()
        found = self.index.search(np.frombuffer(query, dtype="<f4"), count, exact=False)
        return [
            (1.0 - float(d), int(k))
            for k, d in zip(found.keys.tolist(), found.distances.tolist(), strict=True)
        ]


_ANN: dict[tuple, AnnIndex] = {}


def open_ann(db_path: Path, build_id: str | None, dims: int) -> AnnIndex | None:
    """The ANN of this exact build of `db_path`, or None (no package, no file,
    another build, unreadable)."""
    if not build_id or usearch_module() is None or numpy_module() is None:
        return None
    path = ann_name(db_path, build_id)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_ino, stat.st_size, stat.st_mtime_ns)
    ann = _ANN.get(key)
    if ann is None:
        try:
            ann = AnnIndex(path, dims)
        except Exception:  # noqa: BLE001  (corrupt: the exact path answers)
            return None
        _ANN.clear()
        _ANN[key] = ann
    return ann
