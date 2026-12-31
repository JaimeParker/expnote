"""A stdlib-only WebDAV client and the non-secret backup configuration.

`config_home()/backup.toml` names the remote (URL, user name, prefix) and this
machine's `device_id`. It never holds a password: that comes from
`EXPNOTE_WEBDAV_PASSWORD`, then `webdav.key` (mode 0600: the one saved in Settings),
then `~/.netrc`, then (when installed) the optional `keyring` package, and never goes
to a log, to `--json`, to an audit event or to a bundle. A corrupt `backup.toml` is
`CONFIG_INVALID`, never an empty configuration: the next save would overwrite it.

The client uses `http.client` only. It refuses HTTP redirects (a redirect could
carry the Basic credentials to another host), caps and screens `PROPFIND` XML
(no DTD or entity declarations), and retries only transient failures.
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import fcntl
import hashlib
import http.client
import ipaddress
import json
import os
import re
import ssl
import tempfile
import time
import tomllib
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote, unquote, urlsplit
from xml.parsers import expat

from expnote.research.errors import ResearchError
from expnote.workspace import config_home

CONFIG_FILE = "backup.toml"
CONFIG_SCHEMA = 1
CONFIG_LOCK = ".backup-config.lock"
ENV_PASSWORD = "EXPNOTE_WEBDAV_PASSWORD"
KEYRING_SERVICE = "expnote-webdav"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
FORBIDDEN_KEYS = frozenset({"password", "passwd", "secret", "token", "apikey"})
DEFAULT_TIMEOUT = 30
DEFAULT_EVERY_HOURS, MAX_EVERY_HOURS = 24, 720
DEFAULT_KEEP, MAX_KEEP = 3, 100
PASSWORD_FILE = "webdav.key"
# Streaming ceilings: a response beyond them is refused, never buffered.
MAX_XML_BYTES = 2 * 1024 * 1024
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_BLOB_BYTES = 256 * 1024 * 1024
MAX_PACK_BYTES = MAX_BLOB_BYTES + 32 * 1024 * 1024
MAX_BUNDLE_BYTES = 1024 * 1024 * 1024
MAX_GET_BYTES = 64 * 1024 * 1024
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
# Tests set RETRY_DELAY to 0 so a retry never sleeps.
MAX_ATTEMPTS = 4
RETRY_DELAY = 0.5
RETRY_DELAY_CAP = 8.0
CHUNK = 1024 * 256


# ---- secret redaction ---------------------------------------------------------


def redact_secrets(
    text: object, secret: str | None = None, *, username: str | None = None
) -> str:
    """`text` with the password, its Basic token and URL userinfo masked."""
    out = str(text)
    if secret:
        out = out.replace(secret, "***")
        for user in {username or "", ""}:
            token = base64.b64encode(f"{user}:{secret}".encode()).decode()
            out = out.replace(token, "***")
            if token.rstrip("=") != token:
                out = out.replace(token.rstrip("="), "***")
    out = re.sub(
        r"(?i)(authorization:\s*)(?:(basic|bearer|digest)\s+)?\S+",
        lambda m: m.group(1) + (m.group(2) + " " if m.group(2) else "") + "***",
        out,
    )
    out = re.sub(r"(?i)(//[^/\s:@]+:)[^/\s@]+@", r"\1***@", out)
    return out


# ---- configuration ------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class BackupConfig:
    device_id: str
    url: str
    username: str = ""
    prefix: str = ""
    allow_insecure_http: bool = False
    timeout_seconds: int = DEFAULT_TIMEOUT
    # The web server's own uploads (`backup_auto`); off until the user turns them on.
    auto: bool = False
    every_hours: int = DEFAULT_EVERY_HOURS
    keep: int = DEFAULT_KEEP

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    @property
    def remote_id(self) -> str:
        """URL plus prefix: names the remote in `backup-state.json`."""
        return self.url.rstrip("/") + "/" + self.prefix if self.prefix else self.url

    def view(self) -> dict:
        return {
            "url": self.url,
            "username": self.username,
            "prefix": self.prefix,
            "allowInsecureHttp": self.allow_insecure_http,
            "timeoutSeconds": self.timeout_seconds,
            "deviceId": self.device_id,
            "auto": self.auto,
            "everyHours": self.every_hours,
            "keep": self.keep,
        }


def config_path() -> Path:
    return config_home() / CONFIG_FILE


def _invalid_file(message: str) -> ResearchError:
    return ResearchError(
        "CONFIG_INVALID",
        message,
        exit_code=6,
        remediation=f"fix or remove {config_path()}, then try again (the file "
        "holds no password: it can be rewritten with `expnote backup remote set`)",
        details={"path": str(config_path())},
    )


def _bad_value(message: str) -> ResearchError:
    return ResearchError(
        "BACKUP_CONFIG_INVALID",
        message,
        exit_code=2,
        remediation="https://host/path/ is required; http:// only with "
        "--allow-insecure-http",
    )


_ENCODED_TRAVERSAL = re.compile(r"(?i)%(?:2e|2f|5c)")


def _unsafe_text(text: str) -> bool:
    return any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch in "@\uff1a" for ch in text
    )


def _encoded_traversal(text: str) -> bool:
    """A percent-encoded `.`, `/` or `\\` (hiding a traversal from the checks)."""
    return _ENCODED_TRAVERSAL.search(text) is not None


def validate_url(url: str, *, allow_insecure_http: bool) -> str:
    """The normalized URL (trailing slash), or ValueError naming the problem.

    The message never repeats the URL: it may have been typed with credentials.
    """
    if not isinstance(url, str) or not url.strip() or "\0" in url:
        raise ValueError("the remote URL is empty")
    if "@" in url or "\uff1a" in url:
        raise ValueError(
            "the remote URL must not carry credentials; use --username and "
            f"{ENV_PASSWORD}, ~/.netrc or the keyring"
        )
    if _unsafe_text(url):
        raise ValueError("invalid remote URL")
    url = url.strip()
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise ValueError("invalid remote URL") from None
    if parts.scheme not in ("https", "http"):
        raise ValueError("the remote URL must start with https:// (or http://)")
    if not parts.hostname:
        raise ValueError("the remote URL has no host")
    if parts.username is not None or parts.password is not None:
        raise ValueError(
            "the remote URL must not carry credentials; use --username and "
            f"{ENV_PASSWORD}, ~/.netrc or the keyring"
        )
    if parts.query or parts.fragment or "?" in url or "#" in url:
        raise ValueError("the remote URL must not carry a query or fragment")
    if parts.scheme == "http" and not allow_insecure_http:
        raise ValueError(
            "plain http:// sends the Basic credentials in clear text and is "
            "refused; use https:// (or pass --allow-insecure-http to opt in)"
        )
    path = parts.path or "/"
    if "\\" in path or any(seg in ("..", ".") for seg in path.split("/")):
        raise ValueError("the remote URL path must not contain '.' or '..' segments")
    if _encoded_traversal(path):
        raise ValueError("the remote URL path must not contain encoded '.' or '/'")
    if not path.endswith("/"):
        path += "/"
    host = parts.hostname
    netloc = f"[{host}]" if ":" in host else host
    if parts.port:
        netloc += f":{parts.port}"
    return f"{parts.scheme}://{netloc}{path}"


def is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_prefix(prefix: str) -> str:
    if not isinstance(prefix, str) or "\0" in prefix or "\\" in prefix:
        raise ValueError("the prefix is a plain relative path")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in prefix) or _encoded_traversal(
        prefix
    ):
        raise ValueError("the prefix is a plain relative path")
    parts = [p for p in prefix.strip().strip("/").split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError("the prefix must not contain '.' or '..'")
    return "/".join(parts)


def _holds_secret_key(node: object) -> bool:
    """Whether any table or inline table, at any depth, has a secret-named key."""
    if isinstance(node, dict):
        return any(
            str(key).lower() in FORBIDDEN_KEYS or _holds_secret_key(value)
            for key, value in node.items()
        )
    if isinstance(node, list):
        return any(_holds_secret_key(item) for item in node)
    return False


def load_config(*, required: bool = True) -> BackupConfig | None:
    """The saved configuration. Missing: None (or `BACKUP_NOT_CONFIGURED` when
    `required`); unreadable or invalid: `CONFIG_INVALID`."""
    path = config_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if required:
            raise ResearchError(
                "BACKUP_NOT_CONFIGURED",
                "no WebDAV remote is configured",
                exit_code=6,
                remediation="expnote backup remote set https://HOST/PATH/ "
                "--username USER",
            ) from None
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise _invalid_file(f"{CONFIG_FILE} cannot be read: {error}") from error
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise _invalid_file(f"{CONFIG_FILE} is not valid TOML: {error}") from error
    remote = data.get("remote")
    if (
        type(data.get("schema_version")) is not int
        or data["schema_version"] != CONFIG_SCHEMA
        or not isinstance(remote, dict)
        or not isinstance(data.get("device_id"), str)
        or not data["device_id"]
    ):
        raise _invalid_file(f"{CONFIG_FILE} is not a supported backup configuration")
    if _holds_secret_key(data):
        raise _invalid_file(
            f"{CONFIG_FILE} holds a secret key; passwords never belong in it"
        )
    schedule = data.get("auto", {})
    allow = remote.get("allow_insecure_http", False)
    timeout = remote.get("timeout_seconds", DEFAULT_TIMEOUT)
    username = remote.get("username", "")
    prefix = remote.get("prefix", "")
    if (
        not isinstance(allow, bool)
        or type(timeout) is not int
        or not 1 <= timeout <= 600
        or not isinstance(username, str)
        or not isinstance(prefix, str)
        or not isinstance(remote.get("url"), str)
        or not isinstance(schedule, dict)
        or not isinstance(schedule.get("enabled", False), bool)
        or not _whole(schedule.get("every_hours", 1), MAX_EVERY_HOURS)
        or not _whole(schedule.get("keep", 1), MAX_KEEP)
    ):
        raise _invalid_file(f"{CONFIG_FILE} holds a value of the wrong type")
    try:
        url = validate_url(remote["url"], allow_insecure_http=allow)
        prefix = validate_prefix(prefix)
    except ValueError as error:
        raise _invalid_file(f"{CONFIG_FILE}: {error}") from None
    return BackupConfig(
        data["device_id"],
        url,
        username,
        prefix,
        allow,
        timeout,
        schedule.get("enabled", False),
        schedule.get("every_hours", DEFAULT_EVERY_HOURS),
        schedule.get("keep", DEFAULT_KEEP),
    )


def _whole(value: object, most: int) -> bool:
    return type(value) is int and 1 <= value <= most


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def save_config(
    *,
    url: str,
    username: str = "",
    prefix: str = "",
    allow_insecure_http: bool = False,
    timeout_seconds: int = DEFAULT_TIMEOUT,
    auto: bool | None = None,
    every_hours: int | None = None,
    keep: int | None = None,
) -> BackupConfig:
    """Validate and write `backup.toml` atomically with mode 0600.

    What is None stays as it is. Automatic uploads are the user's choice for one
    remote and account: another one switches them off unless `auto` says so.

    An existing but corrupt file raises (it is never overwritten); the device id
    of a valid one is kept, a new one is generated once.
    """
    try:
        clean_url = validate_url(url, allow_insecure_http=allow_insecure_http)
        clean_prefix = validate_prefix(prefix)
    except ValueError as error:
        raise _bad_value(str(error)) from None
    if not 1 <= int(timeout_seconds) <= 600:
        raise _bad_value("--timeout is 1 to 600 seconds")
    if "\n" in username or "\0" in username or ":" in username:
        raise _bad_value("the user name is one line and has no ':'")
    # One writer at a time: two first-time `remote set` calls share one device id.
    config_home().mkdir(parents=True, exist_ok=True)
    with open(config_home() / CONFIG_LOCK, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = load_config(required=False)
        hours = old.every_hours if old else DEFAULT_EVERY_HOURS
        config = BackupConfig(
            old.device_id if old else str(uuid.uuid4()),
            clean_url,
            username,
            clean_prefix,
            allow_insecure_http,
            int(timeout_seconds),
            every_hours=every_hours or hours,
            keep=keep or (old.keep if old else DEFAULT_KEEP),
        )
        same = old and (old.remote_id, old.username) == (config.remote_id, username)
        if auto is None:
            auto = bool(same and old.auto)
        return _write_config(dataclasses.replace(config, auto=auto))


def _write_config(config: BackupConfig) -> BackupConfig:
    body = "\n".join(
        [
            f"schema_version = {CONFIG_SCHEMA}",
            f"device_id = {_toml_string(config.device_id)}",
            "",
            "[remote]",
            f"url = {_toml_string(config.url)}",
            f"username = {_toml_string(config.username)}",
            f"prefix = {_toml_string(config.prefix)}",
            f"allow_insecure_http = {str(config.allow_insecure_http).lower()}",
            f"timeout_seconds = {config.timeout_seconds}",
            "",
            "[auto]",
            f"enabled = {str(config.auto).lower()}",
            f"every_hours = {config.every_hours}",
            f"keep = {config.keep}",
            "",
        ]
    )
    write_private(config_path(), body.encode("utf-8"))
    return config


def write_private(path: Path, body: bytes) -> None:
    """Write `body` to `path` atomically; the file is created with mode 0600."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


# ---- credentials --------------------------------------------------------------


@dataclasses.dataclass
class Credentials:
    username: str
    password: str | None
    source: str  # "env" | "file" | "netrc" | "keyring" | "none"

    def __repr__(self) -> str:  # never show the password
        return f"Credentials(username={self.username!r}, source={self.source!r})"


def resolve_credentials(config: BackupConfig) -> Credentials:
    """The password: env, then the one saved in Settings, ~/.netrc, the keyring."""
    username = config.username
    env = os.environ.get(ENV_PASSWORD)
    if env:
        return Credentials(username, env, "env")
    saved = _saved_password(config)
    if saved:
        return saved
    try:
        import netrc

        entry = netrc.netrc().authenticators(config.host)
        if entry and entry[2] and (not username or entry[0] == username):
            return Credentials(username or entry[0] or "", entry[2], "netrc")
    except (OSError, ImportError, Exception):  # noqa: BLE001 - never fatal
        pass
    try:  # optional, never a dependency
        import keyring  # type: ignore[import-not-found]

        secret = keyring.get_password(KEYRING_SERVICE, f"{username}@{config.host}")
        if secret:
            return Credentials(username, secret, "keyring")
    except Exception:  # noqa: BLE001 - absent or unusable keyring
        pass
    return Credentials(username, None, "none")


def password_path() -> Path:
    return config_home() / PASSWORD_FILE


def _saved_password(config: BackupConfig) -> Credentials | None:
    """The saved password, only for the host and account it was given for."""
    try:
        data = json.loads(password_path().read_text(encoding="utf-8"))
        host, user, secret = data["host"], data["username"], data["password"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if host != config.host or config.username not in ("", user) or not secret:
        return None
    return Credentials(user, secret, "file")


def save_password(config: BackupConfig, password: str | None) -> None:
    """Keep the password of `config`'s host and account in a file of its own (mode
    0600), or with None forget the one kept."""
    if password is None:
        password_path().unlink(missing_ok=True)
        return
    body = {"host": config.host, "username": config.username, "password": password}
    write_private(password_path(), (json.dumps(body) + "\n").encode("utf-8"))


# ---- the client ---------------------------------------------------------------


class WebDavError(ResearchError):
    """A remote failure; `status` is the HTTP status when there was one."""

    def __init__(self, code: str, message: str, *, status: int | None = None, **kw):
        kw.setdefault("exit_code", 6)
        super().__init__(code, message, **kw)
        self.status = status


@dataclasses.dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes = b""

    @property
    def etag(self) -> str | None:
        return self.headers.get("etag")


class HashingFile:
    """A readable that hashes what is read; `seek(0)` restarts the digest."""

    def __init__(self, handle: BinaryIO):
        self._handle = handle
        self._digest = hashlib.sha256()
        self.length = os.fstat(handle.fileno()).st_size

    def read(self, size: int = -1) -> bytes:
        chunk = self._handle.read(size)
        self._digest.update(chunk)
        return chunk

    def seek(self, offset: int, whence: int = 0) -> int:
        self._handle.seek(offset, whence)
        self._digest = hashlib.sha256()
        return offset

    def hexdigest(self) -> str:
        return self._digest.hexdigest()


def _require_whole(declared: str, received: int) -> None:
    """`http.client` returns a body cut short by a dropped connection as if it
    were complete: compare with Content-Length so the attempt is retried."""
    if declared.isdigit() and received != int(declared):
        raise http.client.IncompleteRead(b"", int(declared) - received)


class WebDavClient:
    def __init__(
        self,
        config: BackupConfig,
        credentials: Credentials,
        *,
        max_attempts: int | None = None,
        retry_delay: float | None = None,
        sleep: Callable[[float], None] = time.sleep,
        ssl_context: ssl.SSLContext | None = None,
    ):
        parts = urlsplit(config.url)
        self.config = config
        self.scheme = parts.scheme
        self.host = parts.hostname or ""
        self.port = parts.port or (443 if parts.scheme == "https" else 80)
        self.base_segments = [unquote(s) for s in parts.path.split("/") if s]
        self.prefix_segments = [s for s in config.prefix.split("/") if s]
        self.max_attempts = max_attempts if max_attempts is not None else MAX_ATTEMPTS
        self.retry_delay = retry_delay if retry_delay is not None else RETRY_DELAY
        self._sleep = sleep
        self._ssl_context = ssl_context
        self._password = credentials.password
        self._username = credentials.username
        self.credential_source = credentials.source
        self._auth = None
        if credentials.password is not None:
            raw = f"{credentials.username}:{credentials.password}".encode()
            self._auth = "Basic " + base64.b64encode(raw).decode()

    # -- plumbing

    def _redact(self, text: object) -> str:
        return redact_secrets(text, self._password, username=self._username)

    def redact(self, text: object) -> str:
        """Return `text` with this client's password and Basic token masked."""
        return self._redact(text)

    def _display(self, text: str, limit: int = 256) -> str:
        """A server-supplied header, safe to print: redacted, one line, capped."""
        clean = "".join(ch if ch.isprintable() else " " for ch in str(text))
        return self._redact(clean)[:limit]

    def _fail(self, code: str, message: str, **kw) -> WebDavError:
        return WebDavError(code, self._redact(message), **kw)

    def _segments(self, path: str) -> list[str]:
        parts = [p for p in str(path).split("/") if p]
        if any(p in (".", "..") or "\\" in p or "\0" in p for p in parts):
            raise ValueError(f"unsafe remote path {path!r}")
        return parts

    def target(self, path: str = "", *, collection: bool = False) -> str:
        """The request path for `path` below the prefix."""
        segments = [*self.base_segments, *self.prefix_segments, *self._segments(path)]
        text = "/" + "/".join(quote(s, safe="") for s in segments)
        if collection and not text.endswith("/"):
            text += "/"
        return text

    def _connection(self) -> http.client.HTTPConnection:
        timeout = self.config.timeout_seconds
        if self.scheme == "https":
            context = self._ssl_context or ssl.create_default_context()
            return http.client.HTTPSConnection(
                self.host, self.port, timeout=timeout, context=context
            )
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def _headers(self, extra: dict[str, str] | None) -> dict[str, str]:
        headers = {"User-Agent": "expnote-backup", "Connection": "close"}
        if self._auth:
            headers["Authorization"] = self._auth
        headers.update(extra or {})
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        collection: bool = False,
        **kwargs,
    ) -> Response:
        """One request below the prefix (see `send`)."""
        return self.send(method, self.target(path, collection=collection), **kwargs)

    def send(
        self,
        method: str,
        target: str,
        *,
        body: bytes | BinaryIO | None = None,
        headers: dict[str, str] | None = None,
        max_body: int = MAX_GET_BYTES,
        sink: object | None = None,
    ) -> Response:
        """One request with retries; 3xx is refused, 4xx/5xx are returned.

        With `sink` the body is streamed there (and `Response.body` stays
        empty); otherwise it is read up to `max_body` bytes.
        """
        last = "no attempt"
        for attempt in range(self.max_attempts):
            if attempt:
                delay = self.retry_delay * 2 ** (attempt - 1)
                self._sleep(min(delay, RETRY_DELAY_CAP))
                if body is not None and hasattr(body, "seek"):
                    body.seek(0)
            if sink is not None and hasattr(sink, "reset"):
                sink.reset()  # a failed partial attempt never leaks into the retry
            conn = self._connection()
            try:
                conn.request(method, target, body=body, headers=self._headers(headers))
                resp = conn.getresponse()
                status = resp.status
                response_headers = {k.lower(): v for k, v in resp.getheaders()}
                if 300 <= status < 400 and status != 304:
                    location = urlsplit(response_headers.get("location", "")).hostname
                    raise self._fail(
                        "WEBDAV_REDIRECT_REFUSED",
                        f"{method} was redirected (HTTP {status}"
                        + (f" to {location}" if location else "")
                        + "); redirects are never followed because they could "
                        "carry the credentials to another host",
                        status=status,
                        remediation="set the final https URL with "
                        "`expnote backup remote set`",
                    )
                if status in TRANSIENT_STATUSES and attempt + 1 < self.max_attempts:
                    resp.read(0)
                    last = f"HTTP {status}"
                    continue
                if method == "HEAD":
                    data = b""
                elif sink is not None and 200 <= status < 300:
                    data = b""
                    declared = response_headers.get("content-length", "")
                    if declared.isdigit() and int(declared) > max_body:
                        raise self._fail(
                            "WEBDAV_RESPONSE_TOO_LARGE",
                            f"the response is larger than {max_body} bytes",
                        )
                    received = 0
                    while chunk := resp.read(CHUNK):
                        received += len(chunk)
                        if received > max_body:
                            raise self._fail(
                                "WEBDAV_RESPONSE_TOO_LARGE",
                                f"the response is larger than {max_body} bytes",
                            )
                        sink.write(chunk)
                    _require_whole(declared, received)
                else:
                    data = self._read_limited(resp, max_body)
                return Response(status, response_headers, data)
            except WebDavError:
                raise
            except ssl.SSLError as error:
                raise self._fail(
                    "WEBDAV_TLS_ERROR",
                    f"TLS verification failed for {self.host}: {error}",
                    remediation="the certificate must be valid; no way to skip "
                    "verification is offered",
                ) from None
            except (OSError, http.client.HTTPException) as error:
                last = f"{type(error).__name__}: {error}"
                continue
            finally:
                conn.close()
        raise self._fail(
            "WEBDAV_UNREACHABLE",
            f"{method} {self.host}:{self.port} failed after {self.max_attempts} "
            f"attempt(s): {last}",
            retryable=True,
            remediation="check the network and `expnote backup remote show`, "
            "then retry",
        )

    def _read_limited(self, resp: http.client.HTTPResponse, limit: int) -> bytes:
        declared = resp.getheader("Content-Length", "")
        if declared.isdigit() and int(declared) > limit:
            raise self._fail(
                "WEBDAV_RESPONSE_TOO_LARGE",
                f"the response is larger than {limit} bytes",
            )
        chunks: list[bytes] = []
        size = 0
        while chunk := resp.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise self._fail(
                    "WEBDAV_RESPONSE_TOO_LARGE",
                    f"the response is larger than {limit} bytes",
                )
            chunks.append(chunk)
        _require_whole(declared, size)
        return b"".join(chunks)

    def _screen_xml(self, body: bytes) -> None:
        """Refuse a DTD, entity, notation or external reference in `body`,
        whatever the encoding: expat itself decodes (UTF-8, UTF-16, Latin-1...)
        and reports the declarations before anything is expanded."""

        class _Unsafe(Exception):
            pass

        def refuse(*_args) -> None:
            raise _Unsafe

        parser = expat.ParserCreate()
        parser.StartDoctypeDeclHandler = refuse
        parser.EntityDeclHandler = refuse
        parser.UnparsedEntityDeclHandler = refuse
        parser.NotationDeclHandler = refuse
        parser.ExternalEntityRefHandler = refuse
        try:
            parser.Parse(body, True)
        except _Unsafe:
            raise self._fail(
                "WEBDAV_XML_UNSAFE",
                "the PROPFIND response declares a DTD or entity and was refused",
            ) from None
        except expat.ExpatError:
            raise self._fail(
                "WEBDAV_XML_REFUSED", "the PROPFIND response is not valid XML"
            ) from None

    def _check(self, response: Response, method: str, ok: tuple[int, ...]) -> Response:
        if response.status in ok:
            return response
        status = response.status
        if status in (401, 403):
            raise self._fail(
                "WEBDAV_AUTH_FAILED",
                f"{method} was refused (HTTP {status}): wrong user name or password",
                status=status,
                remediation=f"set {ENV_PASSWORD}, a ~/.netrc entry or the keyring "
                "entry for this user, and check `expnote backup remote show`",
            )
        # 409 to a read: a folder on the way to the file does not exist yet
        if status == 404 or (status == 409 and method in ("GET", "PROPFIND")):
            raise self._fail(
                "WEBDAV_NOT_FOUND", f"{method}: not found (HTTP 404)", status=404
            )
        if status in (429, 503):
            raise self._fail(
                "WEBDAV_BUSY",
                f"{method}: the server is busy or limits how often it may be called "
                f"(HTTP {status})",
                status=status,
                retryable=True,
                remediation="wait (some services count requests per 30 minutes), then "
                "run the command again; packs already sent are not sent again",
            )
        if status in (409, 412):
            raise self._fail(
                "WEBDAV_PRECONDITION_FAILED",
                f"{method}: precondition failed (HTTP {status})",
                status=status,
            )
        raise self._fail(
            "WEBDAV_HTTP_ERROR", f"{method}: unexpected HTTP {status}", status=status
        )

    # -- operations

    def options(self, path: str = "") -> dict:
        response = self._check(
            self.request("OPTIONS", path, collection=True), "OPTIONS", (200, 204)
        )
        return {
            "status": response.status,
            "dav": self._display(response.headers.get("dav", "")),
            "allow": self._display(response.headers.get("allow", "")),
        }

    def mkcol(self, path: str) -> bool:
        """Create a collection; False when it already exists."""
        response = self.request("MKCOL", path, collection=True)
        if response.status == 201:
            return True
        if response.status == 405:  # exists
            return False
        self._check(response, "MKCOL", (201,))
        return False

    def ensure_dirs(self, path: str = "") -> None:
        """MKCOL the prefix and every directory of `path`, parents first."""
        segments = self._segments(path)
        for index in range(len(self.prefix_segments)):
            self._mkcol_target(
                [*self.base_segments, *self.prefix_segments[: index + 1]]
            )
        for index in range(len(segments)):
            self._mkcol_target(
                [*self.base_segments, *self.prefix_segments, *segments[: index + 1]]
            )

    def _mkcol_target(self, segments: list[str]) -> None:
        text = "/" + "/".join(quote(s, safe="") for s in segments) + "/"
        response = self.send("MKCOL", text)
        if response.status not in (201, 405):
            self._check(response, "MKCOL", (201,))

    def get(
        self, path: str, *, max_bytes: int = MAX_GET_BYTES
    ) -> tuple[bytes, str | None]:
        response = self._check(
            self.request("GET", path, max_body=max_bytes), "GET", (200,)
        )
        return response.body, response.etag

    def get_to_file(
        self, path: str, dest: Path, *, max_bytes: int = MAX_BLOB_BYTES
    ) -> tuple[str, int, str | None]:
        """Stream `path` into `dest`: (sha256 hex, bytes, etag).

        At most `max_bytes` are accepted. Every attempt (a retry after a
        transient failure included) starts from an empty file and a fresh digest.
        """
        dest.parent.mkdir(parents=True, exist_ok=True)

        class _Sink:
            def __init__(self, handle):
                self.handle = handle
                self.reset()

            def reset(self) -> None:
                self.handle.seek(0)
                self.handle.truncate(0)
                self.digest = hashlib.sha256()
                self.size = 0

            def write(self, chunk: bytes) -> None:
                self.digest.update(chunk)
                self.size += len(chunk)
                self.handle.write(chunk)

        with open(dest, "wb") as handle:
            sink = _Sink(handle)
            response = self.request("GET", path, sink=sink, max_body=max_bytes)
            self._check(response, "GET", (200,))
        return sink.digest.hexdigest(), sink.size, response.etag

    def head(self, path: str) -> dict | None:
        response = self.request("HEAD", path)
        if response.status in (404, 409):
            return None
        self._check(response, "HEAD", (200,))
        length = response.headers.get("content-length")
        return {
            "etag": response.etag,
            "bytes": int(length) if length and length.isdigit() else None,
        }

    def put(
        self,
        path: str,
        data: bytes | BinaryIO,
        *,
        if_match: str | None = None,
        if_none_match: str | None = None,
        length: int | None = None,
    ) -> str | None:
        headers: dict[str, str] = {"Content-Type": "application/octet-stream"}
        if isinstance(data, bytes):
            headers["Content-Length"] = str(len(data))
        else:
            size = length if length is not None else getattr(data, "length", None)
            if size is None:
                raise ValueError("a streamed upload needs its length")
            headers["Content-Length"] = str(size)
        if if_match:
            headers["If-Match"] = if_match
        if if_none_match:
            headers["If-None-Match"] = if_none_match
        response = self._check(
            self.request("PUT", path, body=data, headers=headers),
            "PUT",
            (200, 201, 204),
        )
        return response.etag

    def move(self, src: str, dst: str, *, overwrite: bool = False) -> None:
        origin = f"{self.scheme}://{self.host}:{self.port}"
        destination = origin + self.target(dst)
        self._check(
            self.request(
                "MOVE",
                src,
                headers={
                    "Destination": destination,
                    "Overwrite": "T" if overwrite else "F",
                },
            ),
            "MOVE",
            (201, 204),
        )

    def delete(self, path: str, *, collection: bool = False) -> None:
        response = self.request("DELETE", path, collection=collection)
        if response.status == 404:
            return
        self._check(response, "DELETE", (200, 202, 204))

    def propfind(self, path: str = "", depth: str = "1") -> list[dict]:
        body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/>'
            b"<d:getcontentlength/><d:getetag/><d:getlastmodified/></d:prop>"
            b"</d:propfind>"
        )
        response = self._check(
            self.request(
                "PROPFIND",
                path,
                body=body,
                headers={
                    "Depth": depth,
                    "Content-Type": "application/xml",
                    "Content-Length": str(len(body)),
                },
                collection=True,
                max_body=MAX_XML_BYTES,
            ),
            "PROPFIND",
            (207,),
        )
        return self._parse_multistatus(response.body)

    def _parse_multistatus(self, body: bytes) -> list[dict]:
        if len(body) > MAX_XML_BYTES:
            raise self._fail(
                "WEBDAV_RESPONSE_TOO_LARGE", "the PROPFIND body is too large"
            )
        self._screen_xml(body)
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            raise self._fail(
                "WEBDAV_XML_REFUSED", "the PROPFIND response is not valid XML"
            ) from None
        own = "/" + "/".join(
            quote(s, safe="") for s in [*self.base_segments, *self.prefix_segments]
        )
        rows = []
        ns = "{DAV:}"
        for item in root.iter(f"{ns}response"):
            href = item.findtext(f"{ns}href") or ""
            path = unquote(urlsplit(href).path)
            base = unquote(own)
            rel = path[len(base) :] if path.startswith(base) else path
            rel = rel.strip("/")
            size = item.findtext(f".//{ns}getcontentlength")
            rows.append(
                {
                    "path": rel,
                    "isDir": item.find(f".//{ns}resourcetype/{ns}collection")
                    is not None,
                    "bytes": int(size) if size and size.isdigit() else None,
                    "etag": item.findtext(f".//{ns}getetag"),
                    "modified": item.findtext(f".//{ns}getlastmodified"),
                }
            )
        return rows
