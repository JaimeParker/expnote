#!/usr/bin/env python3
"""Export the built-in TRPO-to-PPO sample as a static, read-only web demo.

Materializes the sample in temporary expnote homes, builds the real
combined FastAPI app (one SPA shell serving both the Runs and the Research
views), crawls every read-only GET endpoint the UIs use, and
writes ``snapshot.json`` plus the static assets next to it. Callable from
Sphinx (see ``docs/conf.py``) and as a CLI. Requests go straight through
the ASGI interface; no HTTP client dependency is needed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
from collections import deque
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

PROJECT = "ppo"
BASE = f"/api/research/projects/{PROJECT}"
_ID_TOKEN = re.compile(
    r"\b(?:(?:PLAN|PPO-DEC|DSN|RUL|QST|FND|RSK|TERM|DOC|BAT|BR)-\d+|ANN-\d{4,})\b"
)
# Scoped annotation addresses (`DOC-0004/ANN-1`, `topic:<id>/ANN-3`): the
# local number is only unique inside its scope, so it must never be
# collected as a bare `ANN-1` id (the legacy spelling is `ANN-\d{4,}`).
_SCOPED_ANN = re.compile(r"\b(DOC-\d+|topic:[^\s\"'/]+)/ANN-(\d+)\b")
_MEDIA_NAME = re.compile(r"^[\w][\w.\-]*\.(?:svg|png|jpe?g|gif|webp)$")
_MEDIA_URL = re.compile(
    r"/api/research/projects/[^/\s\"']+/(?:image|attachment)/([^\s\"'?#]+)"
)
_DOC_ASSET = re.compile(r"^/api/docs/([^/]+)/assets/(.+)$")
_DOC_ASSET_URL = re.compile(r"/api/docs/([^/\s\"']+)/assets/([^\s\"'?#]+)")
_NOTE_HREF = re.compile(r"#/p/[^/\s\"']+/note/([^?#/\"'\s]+)")
_HEX_SHA = re.compile(r"^[0-9a-f]{7,64}$")
_TOPIC_ID = re.compile(r"^\d{8}_[\w\-]+$")
_TMP_MD = re.compile(r"/tmp/[^\"]+?\.md")
_TMP_ANY = re.compile(r"/tmp/\S+")
_CHARTS_RE = re.compile(r"^/api/docs/([^/]+)/charts$")
_DOC_RE = re.compile(r"^/api/research/projects/ppo/discussions/docs/([^/]+)$")
_OVERVIEW_RES = (
    (re.compile(r"^/api/research/projects/ppo/plans/([^/]+)$"), "plans"),
    (re.compile(r"^/api/research/projects/ppo/ev/([^/]+)$"), "ev"),
    (re.compile(r"^/api/research/projects/ppo/note/([^/]+)$"), "note"),
)
_REVISION_RE = re.compile(r"^/api/research/projects/ppo/revision/([^/]+)$")
_REDACTED = "demo-home"


def _normalize(url: str) -> str:
    """Snapshot key: decoded path plus a sorted query string."""
    parts = urlsplit(url)
    path = unquote(parts.path)
    if not path.startswith("/"):
        path = "/" + path
    query = urlencode(sorted(parse_qsl(parts.query, keep_blank_values=True)))
    return f"{path}?{query}" if query else path


def _sanitize_text(text: str, roots: list[str]) -> str:
    for root in sorted(set(roots), key=len, reverse=True):
        if root and root != "/":
            text = text.replace(root, _REDACTED)
    text = _TMP_MD.sub(_REDACTED + ".md", text)
    return _TMP_ANY.sub(_REDACTED, text)


def _sanitize(value, roots: list[str]):
    if isinstance(value, str):
        return _sanitize_text(value, roots)
    if isinstance(value, list):
        return [_sanitize(item, roots) for item in value]
    if isinstance(value, dict):
        return {key: _sanitize(item, roots) for key, item in value.items()}
    return value


async def _call(app, url: str) -> tuple[int, dict[str, str], bytes]:
    """One GET through the ASGI interface; returns status, headers, body."""
    parts = urlsplit(url)
    path = unquote(parts.path)
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": quote(path, safe="/").encode(),
        "query_string": parts.query.encode(),
        "headers": [[b"host", b"testserver"], [b"accept", b"application/json"]],
        "client": ("testserver", 1),
        "server": ("testserver", 80),
        # Starlette's FileResponse waits for an http.disconnect under older
        # spec versions; this one-shot harness sends only the first request.
        "asgi": {"version": "3.0", "spec_version": "2.4"},
    }
    status: int | None = None
    headers: dict[str, str] = {}
    body = b""

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        nonlocal status, headers, body
        if message["type"] == "http.response.start":
            status = message["status"]
            headers = {
                k.decode("latin-1"): v.decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            body += message.get("body", b"")

    await app(scope, receive, send)
    return status or 0, headers, body


def _seeds() -> list[str]:
    b = BASE
    urls = [
        "/api/research/projects",
        "/api/research/layout",
        "/api/research/theme",
        "/api/app/bootstrap",
        f"{b}/home",
        f"{b}/plans",
        f"{b}/plans?include_archived=true",
        f"{b}/plans?include_archived=true&ids_only=true",
        f"{b}/plans?ids_only=true",
        f"{b}/decisions",
        f"{b}/ev",
        f"{b}/todos",
        f"{b}/todos?include_done=true",
        f"{b}/todos?include_dropped=true",
        f"{b}/todos?include_done=true&include_dropped=true",
        f"{b}/check",
        f"{b}/check?level=FAIL,WARN",
        f"{b}/check?level=FAIL",
        f"{b}/check?level=FAIL,WARN,INFO",
        f"{b}/doctor",
        f"{b}/templates",
        f"{b}/storage",
        f"{b}/methodology",
        f"{b}/methodology/blueprint",
        # The page's "View v1" button fetches this exact historical version.
        f"{b}/methodology/blueprint/versions/1",
        f"{b}/methodology/batch-actions",
        f"{b}/discussions",
        "/api/collections",
        "/api/stats",
        "/api/runs",
        "/api/docs",
        "/api/benchmarks",
        "/api/wandb/cache",
        # Run templates drive the run page and list; rigs are listed when present.
        # The media routes (file/info/rows) are deliberately not part of the demo.
        "/api/run-templates",
        "/api/rigs",
    ]
    for sources in ("false", "true"):
        for include_all in ("false", "true"):
            urls.append(
                f"{b}/methodology/map?with_sources={sources}&include_all={include_all}"
            )
    for term in ("TRPO", "PPO", "KL", "plan", "trust"):
        urls.append(f"{b}/search?q={term}")
    return urls


class _Found:
    """Identifiers discovered while walking JSON payloads."""

    def __init__(self) -> None:
        self.ids: set[str] = set()
        self.stems: set[str] = set()
        self.topics: set[str] = set()
        self.media: set[str] = set()
        self.source_refs: set[str] = set()
        self.revisions: set[str] = set()
        self.run_ids: set[str] = set()
        self.run_doc_ids: set[str] = set()
        self.benchmark_ids: set[str] = set()
        self.collection_ids: set[str] = set()
        self.run_topic_ids: set[str] = set()
        self.charts: set[tuple[str, str]] = set()
        self.assets: set[str] = set()
        # (scope, address) pairs: scope is a DOC id or `topic:<topic_id>`.
        self.ann_addrs: set[tuple[str, str]] = set()


def _collect(payload, src_key: str, found: _Found) -> None:
    path = urlsplit(src_key).path
    charts_match = _CHARTS_RE.match(path)
    is_runs_ui = path.startswith(
        ("/api/runs", "/api/collections", "/api/topics", "/api/docs", "/api/benchmarks")
    )

    def visit(node, key: str | None) -> None:
        if isinstance(node, dict):
            for child_key, child in node.items():
                if child_key == "ref" and isinstance(child, int):
                    found.source_refs.add(str(child))
                if child_key == "id" and isinstance(child, str):
                    if path == "/api/runs" or path.startswith("/api/topics/"):
                        found.run_ids.add(child)
                    elif path == "/api/docs":
                        found.run_doc_ids.add(child)
                    elif path == "/api/benchmarks":
                        found.benchmark_ids.add(child)
                    elif path == "/api/collections":
                        found.collection_ids.add(child)
                    elif charts_match:
                        found.charts.add((charts_match.group(1), child))
                visit(child, child_key)
            return
        if isinstance(node, list):
            for item in node:
                visit(item, key)
            return
        if not isinstance(node, str):
            return
        for scope, local in _SCOPED_ANN.findall(node):
            found.ann_addrs.add((scope, f"{scope}/ANN-{local}"))
        found.ids.update(_ID_TOKEN.findall(node))
        found.ids.update(re.findall(r"\bRES-[A-Z]+-\d+\b", node))
        for name in _MEDIA_URL.findall(node):
            found.media.add(unquote(name).rsplit("/", 1)[-1])
        for doc_id, asset in _DOC_ASSET_URL.findall(node):
            found.assets.add(f"/api/docs/{doc_id}/assets/{unquote(asset)}")
        for stem in _NOTE_HREF.findall(node):
            found.stems.add(unquote(stem))
        if key == "stem" and node:
            found.stems.add(node)
        if _MEDIA_NAME.match(node) and key in {
            "figures", "figure", "images", "image", "name", "thumb", "file",
        }:
            found.media.add(node)
        if node.endswith(".md") and "/" in node:
            found.stems.add(Path(node).stem)
        if key in ("topic_id", "round_id", "folder_rel", "topic") and node:
            if is_runs_ui and key == "topic_id":
                found.run_topic_ids.add(node)
            elif _TOPIC_ID.match(node):
                found.topics.add(node)
        if key and "revision" in key.lower() and _HEX_SHA.match(node):
            found.revisions.add(node)
        if _TOPIC_ID.match(node) and key in ("raisedIn", "topics", "group"):
            found.topics.add(node)

    visit(payload, None)


def _expand(found: _Found, queued: set[str], enqueue) -> None:
    """Turn newly discovered identifiers into crawl URLs (once each)."""

    def once(tag: str, value: str, url: str) -> None:
        marker = f"{tag}:{value}"
        if marker not in queued:
            queued.add(marker)
            enqueue(url)

    for ident in sorted(found.ids):
        enc = quote(ident, safe="")
        if ident.startswith("PLAN-"):
            once("plan", ident, f"{BASE}/plans/{enc}")
            once("plan-bundle", ident, f"{BASE}/plans/{enc}/bundle")
            once("plan-annotated", ident, f"{BASE}/plans/{enc}?annotations=1")
        if ident.startswith("PPO-DEC-"):
            once("decision", ident, f"{BASE}/decisions/{enc}")
        if ident.startswith("DSN-"):
            once("meth-trace", ident, f"{BASE}/methodology/trace/{enc}")
        if re.match(r"^(?:DSN|RUL|QST|FND|RSK|TERM|DOC|ANN|BAT|BR)-\d+$", ident):
            once("meth-record", ident, f"{BASE}/methodology/records/{enc}")
        if ident.startswith("DOC-"):
            once("discuss-doc", ident, f"{BASE}/discussions/docs/{enc}")
        once("record", ident, f"{BASE}/record/{enc}")
    for stem in sorted(found.stems):
        enc = quote(stem, safe="")
        once("note", stem, f"{BASE}/note/{enc}")
        once("record-stem", stem, f"{BASE}/record/{enc}")
        if stem.startswith("EV--"):
            once("ev-detail", stem, f"{BASE}/ev/{enc}")
            once("ev-annotated", stem, f"{BASE}/ev/{enc}?annotations=1")
        if stem.startswith("RES--"):
            once("result-annotated", stem, f"{BASE}/note/{enc}?annotations=1")
    for topic in sorted(found.topics):
        enc = quote(topic, safe="")
        once("topic", topic, f"{BASE}/discussions/topics/{enc}")
        once("topic-rounds", topic, f"{BASE}/discussions/rounds/{enc}")
        once("topic-map", topic, f"{BASE}/discussions/topics/{enc}/map")
        once("topic-diagrams", topic, f"{BASE}/discussions/topics/{enc}/diagrams")
        once(
            "topic-find",
            topic,
            f"{BASE}/discussions/topics/{enc}/find?q=KL&versions=0",
        )
        once(
            "topic-find-v",
            topic,
            f"{BASE}/discussions/topics/{enc}/find?q=KL&versions=1",
        )
        once("meth-topic", topic, f"{BASE}/methodology/records/{enc}")
    for ref in sorted(found.source_refs):
        once("source", ref, f"{BASE}/methodology/sources/{quote(ref, safe='')}/view")
    for sha in sorted(found.revisions):
        once("revision", sha, f"{BASE}/revision/{quote(sha, safe='')}")
    for run_id in sorted(found.run_ids):
        enc = quote(run_id, safe="")
        once("run", run_id, f"/api/runs/{enc}")
        once("run-wandb", run_id, f"/api/runs/{enc}/wandb?cached_only=true")
        once("run-tb", run_id, f"/api/runs/{enc}/tensorboard?cached_only=true")
    for doc_id in sorted(found.run_doc_ids):
        enc = quote(doc_id, safe="")
        once("run-doc", doc_id, f"/api/docs/{enc}")
        once("run-doc-charts", doc_id, f"/api/docs/{enc}/charts")
    for chart_doc, chart_id in sorted(found.charts):
        once(
            "chart",
            f"{chart_doc}/{chart_id}",
            f"/api/docs/{quote(chart_doc, safe='')}/charts/{quote(chart_id, safe='')}",
        )
    for benchmark_id in sorted(found.benchmark_ids):
        enc_b = quote(benchmark_id, safe="")
        once("benchmark", benchmark_id, f"/api/benchmarks/{enc_b}")
    for collection_id in sorted(found.collection_ids):
        enc = quote(collection_id, safe="")
        once("collection", collection_id, f"/api/collections/{enc}")
        once("collection-topics", collection_id, f"/api/collections/{enc}/topics")
    for topic_id in sorted(found.run_topic_ids):
        once("run-topic", topic_id, f"/api/topics/{quote(topic_id, safe='')}/runs")
    for asset in sorted(found.assets):
        once("doc-asset", asset, asset)
    # Scoped annotations are crawled through the page that owns their
    # scope, keyed by (scope, address). The URL carries no `ann=`
    # parameter, so every annotation of one document shares a single
    # fetch of that page (the crawl's seen-set dedupes by URL); the
    # per-version pages are added by `_expand_payload`.
    for scope, address in sorted(found.ann_addrs):
        if scope.startswith("DOC-"):
            page = f"{BASE}/discussions/docs/{quote(scope, safe='')}"
        else:
            topic = scope.removeprefix("topic:")
            page = f"{BASE}/discussions/topics/{quote(topic, safe='')}"
        marker = f"ann-page:{scope}:{address}"
        if marker not in queued:
            queued.add(marker)
            fetch_marker = f"ann-fetch:{page}"
            if fetch_marker not in queued:
                queued.add(fetch_marker)
                enqueue(page)


def _expand_rigs(path: str, payload, queued: set[str], enqueue) -> None:
    """Rig cards read one rig and each revision a run points at."""

    def once(url: str) -> None:
        if url not in queued:
            queued.add(url)
            enqueue(url)

    if path == "/api/rigs" and isinstance(payload, list):
        for rig in payload:
            if isinstance(rig, dict) and isinstance(rig.get("id"), str):
                once(f"/api/rigs/{quote(rig['id'], safe='')}")
    elif re.fullmatch(r"/api/rigs/[^/]+", path) and isinstance(payload, dict):
        enc = quote(str(payload.get("id", "")), safe="")
        for revision in payload.get("revisions") or []:
            if isinstance(revision, dict) and isinstance(revision.get("rev"), int):
                once(f"/api/rigs/{enc}/revisions/{revision['rev']}")


def _expand_payload(
    found: _Found, src_key: str, payload, queued: set[str], enqueue
) -> None:
    """URL families that depend on one response's own shape."""
    path = urlsplit(src_key).path
    _expand_rigs(path, payload, queued, enqueue)
    doc_match = _DOC_RE.match(path)
    if doc_match and isinstance(payload, dict):
        data = payload.get("data") or {}
        seqs = [
            str(v["version_seq"])
            for v in data.get("versions", [])
            if isinstance(v, dict) and "version_seq" in v
        ]
        if data.get("current_version_seq") is not None:
            seqs.append(str(data["current_version_seq"]))
        doc_id = doc_match.group(1)
        for seq in sorted(set(seqs)):
            marker = f"doc-version:{doc_id}:{seq}"
            if marker not in queued:
                queued.add(marker)
                url = f"{BASE}/discussions/docs/{quote(doc_id, safe='')}?version={seq}"
                queued.add(f"ann-fetch:{url}")
                enqueue(url)
        for src_seq in sorted(set(seqs)):
            for dst_seq in sorted(set(seqs)):
                if src_seq == dst_seq:
                    continue
                marker = f"doc-diff:{doc_id}:{src_seq}:{dst_seq}"
                if marker not in queued:
                    queued.add(marker)
                    enqueue(
                        f"{BASE}/discussions/docs/{quote(doc_id, safe='')}"
                        f"/diff?from={src_seq}&to={dst_seq}"
                    )
        # Annotations ride on their version's page: keyed by (doc,
        # address), but the URL is the shared version page, so the
        # crawl fetches each version's HTML once, not once per
        # annotation. The seen-set in `_crawl` drops the duplicates.
        ann_rows = [
            row
            for rows in (data.get("annotations"), data.get("carriedOpen"))
            for row in (rows or [])
            if isinstance(row, dict) and row.get("address")
        ]
        for row in ann_rows:
            seq = row.get("version_seq")
            if seq is None:
                continue
            marker = f"ann-page:{doc_id}:{row['address']}:{seq}"
            if marker not in queued:
                queued.add(marker)
                url = (
                    f"{BASE}/discussions/docs/{quote(doc_id, safe='')}"
                    f"?version={seq}"
                )
                fetch_marker = f"ann-fetch:{url}"
                if fetch_marker not in queued:
                    queued.add(fetch_marker)
                    enqueue(url)
    for overview_re, route_prefix in _OVERVIEW_RES:
        match = overview_re.match(path)
        if not match or not isinstance(payload, dict):
            continue
        data = payload.get("data") or {}
        block = data.get("annotation") if isinstance(data, dict) else None
        if not isinstance(block, dict):
            continue
        # Page identity comes from the fetched route itself; the block
        # supplies the kind (result vs analysis on the note route) and
        # the recorded versions.
        ident = unquote(match.group(1))
        kind = block.get("kind") or "plan"
        page = f"{BASE}/{route_prefix}/{quote(ident, safe='')}"
        seqs = {
            str(v["version_seq"])
            for v in block.get("versions", [])
            if isinstance(v, dict) and "version_seq" in v
        }
        shown_sha = block.get("sha256")
        for seq in sorted(seqs):
            marker = f"overview-version:{kind}:{ident}:{seq}"
            if marker not in queued:
                queued.add(marker)
                url = f"{page}?annotations=1&version={seq}"
                queued.add(f"ann-fetch:{url}")
                enqueue(url)
            if shown_sha:
                dmarker = f"overview-diff:{kind}:{ident}:{seq}:current"
                if dmarker not in queued:
                    queued.add(dmarker)
                    enqueue(
                        f"{BASE}/documents"
                        f"/{quote(str(kind), safe='')}/{quote(ident, safe='')}/diff"
                        f"?from={seq}&to=current&sha={shown_sha}"
                    )
        for row in block.get("annotations", []) or []:
            if not isinstance(row, dict) or not row.get("address"):
                continue
            seq = row.get("version_seq")
            if seq is None:
                seq = block.get("versionSeq")
            if seq is None:
                continue
            marker = f"ann-page:{block.get('docId')}:{row['address']}:{seq}"
            if marker not in queued:
                queued.add(marker)
                url = f"{page}?annotations=1&version={seq}"
                fetch_marker = f"ann-fetch:{url}"
                if fetch_marker not in queued:
                    queued.add(fetch_marker)
                    enqueue(url)
    revision_match = _REVISION_RE.match(path)
    if revision_match and isinstance(payload, dict):
        data = payload.get("data") or {}
        for sha in (data.get("files") or {}).values():
            if isinstance(sha, str) and _HEX_SHA.match(sha):
                marker = f"revision-file:{sha}"
                if marker not in queued:
                    queued.add(marker)
                    enqueue(f"{BASE}/revision-file/{quote(sha, safe='')}")


_ABS_RESEARCH = re.compile(r"(?<![\w/])/research/")
_TOKEN_META = re.compile(r'(<meta name="expnote-token" content=")[^"]*(")')


def _relative_prefix(depth: int) -> str:
    return "./" if depth == 0 else "../" * depth


def _rewrite_research_tree(source: Path, dest: Path, shell: str | None = None) -> None:
    """Copy the research static tree with ``/research/`` made relative.

    A module in a sub-directory (``runs/*.js``) reaches the tree root with the
    matching number of ``../``. ``shell`` is the page the live server renders for
    ``/research/``; it becomes ``index.html`` with the write token blanked.
    """
    shutil.copytree(
        source,
        dest,
        ignore=shutil.ignore_patterns("research.html"),
    )
    for path in sorted(dest.rglob("*")):
        if not path.is_file() or path.suffix not in {".js", ".css", ".html"}:
            continue
        text = path.read_text(encoding="utf-8")
        prefix = _relative_prefix(len(path.relative_to(dest).parts) - 1)
        rewritten = _ABS_RESEARCH.sub(prefix, text)
        if path.name == "charts.js":
            # Plotly is a build-time asset next to the research tree; its zh-CN locale
            # ships inside the tree. Both load lazily by local path.
            rewritten = rewritten.replace(
                '"/assets/plotly.min.js"', '"../assets/plotly.min.js"'
            ).replace(
                '"/assets/plotly-locale-zh-cn.js"', '"./plotly-locale-zh-cn.js"'
            )
        if rewritten != text:
            path.write_text(rewritten, encoding="utf-8")
    index = shell if shell is not None else (source / "research.html").read_text(
        encoding="utf-8"
    )
    index = _TOKEN_META.sub(r"\1\2", index)
    index = _ABS_RESEARCH.sub("./", index)
    # The switch links stay inside the one static shell.
    index = index.replace(
        'id="runsLink" href="/"', 'id="runsLink" href="./index.html#/collections"'
    )
    index = index.replace(
        'id="researchLink" href="./"', 'id="researchLink" href="./index.html"'
    )
    shim = '<script src="../demo-shim.js"></script>'
    module = '<script type="module" src="./research.js"></script>'
    if module in index:
        index = index.replace(module, f"{shim}\n  {module}", 1)
    elif shim not in index:
        index = index.replace("</body>", f"  {shim}\n</body>", 1)
    (dest / "index.html").write_text(index, encoding="utf-8")


# Old links to `runs/index.html` keep working: the page forwards (query and hash
# kept) to the single shell, whose Runs views live under `#/collections`,
# `#/run/<id>`...
_RUNS_STUB = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>expnote runs</title>
  <script src="../demo-shim.js"></script>
</head>
<body></body>
</html>
"""


async def _crawl(app, out_dir: Path, repo_root: Path, roots: list[str]) -> dict:
    queue = deque(_seeds())
    seen: set[str] = set()
    queued: set[str] = set()
    routes: dict[str, dict] = {}
    found = _Found()
    saved_assets: list[str] = []

    def enqueue(url: str) -> None:
        queue.append(url)

    while queue:
        url = queue.popleft()
        key = _normalize(url)
        if key in seen:
            continue
        seen.add(key)
        asset_match = _DOC_ASSET.match(urlsplit(url).path)
        status, headers, body = await _call(app, key)
        if asset_match and status == 200:
            rel = Path("assets/docs") / asset_match.group(1) / asset_match.group(2)
            target = out_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            saved_assets.append(rel.as_posix())
            continue
        if status != 200:
            continue
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        payload = _sanitize(payload, roots)
        routes[key] = {
            "status": 200,
            "contentType": headers.get("content-type", "application/json"),
            "body": payload,
        }
        _collect(payload, key, found)
        _expand(found, queued, enqueue)
        _expand_payload(found, key, payload, queued, enqueue)

    # Real static files and the one shell; Plotly comes from the build-time server.
    status, _headers, shell = await _call(app, "/research/")
    _rewrite_research_tree(
        repo_root / "expnote/research/static",
        out_dir / "research",
        shell.decode("utf-8") if status == 200 else None,
    )
    runs_dir = out_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    (runs_dir / "index.html").write_text(_RUNS_STUB, encoding="utf-8")
    status, _headers, body = await _call(app, "/assets/plotly.min.js")
    if status == 200 and body:
        assets_dir = out_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        (assets_dir / "plotly.min.js").write_bytes(body)

    media_saved: list[str] = []
    for name in sorted(found.media):
        fetched = False
        for kind in ("image", "attachment"):
            status, _headers, body = await _call(
                app, f"{BASE}/{kind}/{quote(name, safe='')}"
            )
            if status == 200 and body:
                target = out_dir / "research/media" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                media_saved.append(name)
                fetched = True
                break
        del fetched

    shim_src = repo_root / "docs/_static/js/demo-shim.js"
    if shim_src.is_file():
        shutil.copy2(shim_src, out_dir / "demo-shim.js")

    snapshot = {
        "project": PROJECT,
        "routes": routes,
        "media": sorted(set(media_saved)),
        "assets": sorted(set(saved_assets)),
    }
    text = json.dumps(snapshot, ensure_ascii=False, sort_keys=True)
    for root in roots:
        if root and root != "/":
            text = text.replace(root, _REDACTED)
    text = _TMP_MD.sub(_REDACTED + ".md", text)
    text = _TMP_ANY.sub(_REDACTED, text)
    (out_dir / "snapshot.json").write_text(text + "\n", encoding="utf-8")
    return {
        "routes": len(routes),
        "media": len(set(media_saved)),
        "assets": len(set(saved_assets)),
        "outDir": str(out_dir),
    }



def _absolute_strings(value, out: list[str]) -> None:
    if isinstance(value, str) and value.startswith("/"):
        out.append(value)
    elif isinstance(value, list):
        for item in value:
            _absolute_strings(item, out)
    elif isinstance(value, dict):
        for item in value.values():
            _absolute_strings(item, out)


def export_demo_app(out_dir: Path, repo_root: Path) -> dict:
    """Materialize the sample in a temp home and export the static demo.

    ``repo_root`` is the checkout root (so ``expnote`` and the research
    static files are importable/readable). Previous environment values
    for the expnote homes are restored afterwards.
    """
    out_dir = Path(out_dir)
    repo_root = Path(repo_root).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from expnote.research import demo as demo_module

    init_demo = getattr(demo_module, "init_demo", None) or demo_module.materialize
    metadata = demo_module.metadata

    saved_env = {
        name: os.environ.get(name)
        for name in ("EXPNOTE_CONFIG_HOME", "EXPNOTE_DATA_HOME")
    }
    roots: list[str] = []
    with tempfile.TemporaryDirectory(prefix="expnote-demo-") as tmp_name:
        tmp_root = Path(tmp_name).resolve()
        config_home = tmp_root / "config"
        data_home = tmp_root / "data"
        config_home.mkdir(parents=True, exist_ok=True)
        data_home.mkdir(parents=True, exist_ok=True)
        roots.extend([str(tmp_root), str(config_home), str(data_home)])
        os.environ["EXPNOTE_CONFIG_HOME"] = str(config_home)
        os.environ["EXPNOTE_DATA_HOME"] = str(data_home)
        try:
            payload = init_demo()
            _absolute_strings(payload, roots)
            from expnote.web import create_app
            from expnote.workspace import resolve_workspace

            ctx = resolve_workspace(workspace=metadata()["workspace"])
            app = create_app(ctx.root, state_dir=ctx.workspace_dir, research=True)
            return asyncio.run(_crawl(app, out_dir, repo_root, roots))
        finally:
            for name, previous in saved_env.items():
                if previous is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = previous


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
    )
    args = parser.parse_args(argv)
    result = export_demo_app(args.out_dir, args.repo_root)
    print(
        f"demo exported: {result['routes']} routes, {result['media']} media "
        f"-> {result['outDir']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
