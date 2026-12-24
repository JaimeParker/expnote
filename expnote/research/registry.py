"""Project registry (~/.config/expnote/projects.toml) and path revalidation."""

from __future__ import annotations

import dataclasses
import json
import os
import re
import tomllib
import uuid
from pathlib import Path

from expnote.path_guard import is_under
from expnote.research.errors import ResearchError
from expnote.research.profile import Profile, ProfileNote, read_profile_note
from expnote.workspace import config_home, data_home

REGISTRY_FILE = "projects.toml"


# Logical prefix of paths under an external discussions root (audit records,
# file keys); never a real directory name.
DISCUSS_PREFIX = Path("@discuss")


def registry_path() -> Path:
    return config_home() / REGISTRY_FILE


def content_root(project_id: str) -> Path:
    """The root of a detached project (`expnote project detach`), which takes the
    place of its vault. Outside the state directory on purpose: `file_key` gives a
    path below the state directory a key without `@vault/`."""
    return data_home() / "research" / "content" / project_id.replace("/", "_")


@dataclasses.dataclass
class ProjectEntry:
    id: str
    name: str
    vault_id: str
    vault_root: str
    project_dir: str
    images_dir: str
    profile_note: str
    vault_root_alternates: list[str] = dataclasses.field(default_factory=list)
    workspaces: list[str] = dataclasses.field(default_factory=list)
    quiet_window_seconds: int = 10

    # "vault" (notes in the project's local folder), "split" (drafts in a
    # shared folder, reviewed copies published) or "managed" (a standalone
    # project that lives entirely under its state directory).
    layout: str = "vault"
    # Where Overview documents live: "file" (Markdown files) or "sqlite"
    # (`annotations.sqlite`, schema v23).
    carrier: str = "file"
    results_in_vault: bool = False
    evidence_in_vault: bool = False
    # Absolute directory holding the discussion topic folders, outside the
    # vault; empty = `<material dir>/<discuss folder>` (the default).
    discussions_dir: str = ""
    # The vault a detached project left: no run projection writes there.
    former_vault_roots: list[str] = dataclasses.field(default_factory=list)

    @property
    def detached(self) -> bool:
        """Whether the project's files live in expnote's own content root."""
        return self.layout == "split" and _slashes(self.vault_root) == _slashes(
            str(content_root(self.id))
        )

    def storage(self, kind: str) -> str:
        """Where a kind's documents live: `sqlite` (managed projects, whose
        documents are carried by annotations.sqlite), `vault` or `research`."""
        if self.layout == "managed":
            return "sqlite"
        in_vault = (
            self.evidence_in_vault
            if kind in {"ev", "appendix"}
            else self.results_in_vault
        )
        return (
            "vault"
            if self.layout == "vault" or in_vault
            else "research"
        )

    @property
    def workflow(self) -> bool:
        """Whether lifecycle state lives in `decisions.sqlite` (split and
        managed projects) rather than in each note's own frontmatter."""
        return self.layout in ("split", "managed")

    PATH_KEYS = ("vault_root", "project_dir", "images_dir", "profile_note")


@dataclasses.dataclass
class Registry:
    active_project: str | None = None
    projects: dict[str, ProjectEntry] = dataclasses.field(default_factory=dict)


def _invalid(path: Path, message: str) -> ResearchError:
    return ResearchError(
        "REGISTRY_INVALID", f"{path}: {message}", exit_code=6,
        remediation="repair or remove the registry file",
    )  # fmt: skip


_ABSOLUTE_TEXT = re.compile(r"(/|\\\\|[A-Za-z]:[\\/])")


def _text_field(path: Path, project_id: str, raw: dict, key: str) -> str:
    value = raw[key]
    if not isinstance(value, str) or not value:
        raise _invalid(
            path, f"project {project_id!r}: {key} must be a non-empty string"
        )
    return value


LAYOUTS = ("vault", "split", "managed")
CARRIERS = ("file", "sqlite")


def _choice(path: Path, project_id: str, raw: dict, key: str, allowed, default) -> str:
    value = raw.get(key, default)
    if value not in allowed:
        raise _invalid(
            path,
            f"project {project_id!r}: {key} must be one of {', '.join(allowed)}",
        )
    return value


def _list_field(path: Path, project_id: str, raw: dict, key: str) -> list[str]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise _invalid(path, f"project {project_id!r}: {key} must be a list of strings")
    return list(value)


def _absolute_field(path: Path, project_id: str, key: str, value: str) -> str:
    """A vault root must be absolute (POSIX, UNC or a drive letter), else a
    vault hidden behind a relative root would never be found by the guards."""
    if not _ABSOLUTE_TEXT.match(value):
        raise _invalid(path, f"project {project_id!r}: {key} must be absolute")
    return value


def load_registry(path: Path | None = None) -> Registry:
    path = path or registry_path()
    # `exists()` follows links and `lexists()` hides permission errors: only
    # `FileNotFoundError` means a genuinely missing registry file.
    try:
        os.lstat(path)
    except FileNotFoundError:
        return Registry()
    except OSError as error:
        raise ResearchError(
            "REGISTRY_INVALID", f"cannot read {path}: {error}", exit_code=6
        ) from None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, OSError) as error:
        raise ResearchError(
            "REGISTRY_INVALID", f"cannot read {path}: {error}", exit_code=6
        ) from None
    active = data.get("active_project")
    if active is not None and not isinstance(active, str):
        raise _invalid(path, "active_project must be a string")
    projects = data.get("projects", {})
    if not isinstance(projects, dict):
        raise _invalid(path, "projects must be a table")
    registry = Registry(active_project=active)
    for project_id, raw in projects.items():
        if not isinstance(raw, dict):
            raise _invalid(path, f"project {project_id!r} must be a table")
        try:
            vault_root = _text_field(path, project_id, raw, "vault_root")
            _absolute_field(path, project_id, "vault_root", vault_root)
            alternates = _list_field(path, project_id, raw, "vault_root_alternates")
            for item in alternates:
                _absolute_field(path, project_id, "vault_root_alternates", item)
            former = _list_field(path, project_id, raw, "former_vault_roots")
            for item in former:
                _absolute_field(path, project_id, "former_vault_roots", item)
            registry.projects[project_id] = ProjectEntry(
                id=project_id,
                name=raw.get("name", project_id),
                vault_id=raw["vault_id"],
                vault_root=vault_root,
                project_dir=_text_field(path, project_id, raw, "project_dir"),
                images_dir=_text_field(path, project_id, raw, "images_dir"),
                profile_note=_text_field(path, project_id, raw, "profile_note"),
                vault_root_alternates=alternates,
                workspaces=_list_field(path, project_id, raw, "workspaces"),
                quiet_window_seconds=int(raw.get("quiet_window_seconds", 10)),
                layout=_choice(path, project_id, raw, "layout", LAYOUTS, "vault"),
                carrier=_choice(path, project_id, raw, "carrier", CARRIERS, "file"),
                results_in_vault=raw.get("results_in_vault", False),
                evidence_in_vault=raw.get("evidence_in_vault", False),
                discussions_dir=raw.get("discussions_dir", ""),
                former_vault_roots=former,
            )
        except KeyError as error:
            raise ResearchError(
                "REGISTRY_INVALID",
                f"project {project_id!r} in {path} lacks key {error}",
                exit_code=6,
            ) from None
        except (TypeError, ValueError) as error:
            raise _invalid(path, f"project {project_id!r}: {error}") from None
    return registry


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_list(values: list[str]) -> str:
    return "[" + ", ".join(_toml_string(v) for v in values) + "]"


def dump_registry(registry: Registry) -> str:
    """Deterministic emitter: fixed key order, projects sorted by id."""
    lines = []
    if registry.active_project:
        lines.append(f"active_project = {_toml_string(registry.active_project)}")
        lines.append("")
    for project_id in sorted(registry.projects):
        entry = registry.projects[project_id]
        lines.append(f"[projects.{_toml_string(project_id)}]")
        lines.append(f"name = {_toml_string(entry.name)}")
        lines.append(f"vault_id = {_toml_string(entry.vault_id)}")
        lines.append(f"vault_root = {_toml_string(entry.vault_root)}")
        lines.append(
            f"vault_root_alternates = {_toml_list(entry.vault_root_alternates)}"
        )
        lines.append(f"project_dir = {_toml_string(entry.project_dir)}")
        lines.append(f"images_dir = {_toml_string(entry.images_dir)}")
        lines.append(f"profile_note = {_toml_string(entry.profile_note)}")
        lines.append(f"workspaces = {_toml_list(entry.workspaces)}")
        if entry.layout in ("split", "managed"):
            lines.append(f'layout = "{entry.layout}"')
        if entry.carrier != "file":
            lines.append(f"carrier = {_toml_string(entry.carrier)}")
        if entry.evidence_in_vault:
            lines.append("evidence_in_vault = true")
        if entry.results_in_vault:
            lines.append("results_in_vault = true")
        if entry.discussions_dir:
            lines.append(f"discussions_dir = {_toml_string(entry.discussions_dir)}")
        if entry.former_vault_roots:
            lines.append(f"former_vault_roots = {_toml_list(entry.former_vault_roots)}")
        lines.append(f"quiet_window_seconds = {int(entry.quiet_window_seconds)}")
        lines.append("")
    return "\n".join(lines)


def save_registry(registry: Registry, path: Path | None = None) -> Path:
    path = path or registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(dump_registry(registry), encoding="utf-8")
    os.replace(temp, path)
    return path


# ---- paths ------------------------------------------------------------------


def _slashes(path: str) -> str:
    return path.replace("\\", "/").rstrip("/")


def convert_drive_path(path: str) -> str | None:
    """`D:/x` <-> `/mnt/d/x`; None when the path has neither form."""
    windows = re.fullmatch(r"([A-Za-z]):/(.*)", _slashes(path) + "/")
    if windows:
        rest = windows.group(2).rstrip("/")
        return f"/mnt/{windows.group(1).lower()}" + (f"/{rest}" if rest else "")
    mounted = re.fullmatch(r"/mnt/([A-Za-z])(?:/(.*))?", _slashes(path))
    if mounted:
        rest = mounted.group(2) or ""
        return f"{mounted.group(1).upper()}:/{rest}"
    return None


def rebase(path: str, old_root: str, new_root: str) -> str:
    """Replace the `old_root` prefix of `path` with `new_root`."""
    path_s, old_s = _slashes(path), _slashes(old_root)
    if path_s == old_s:
        return _slashes(new_root)
    if path_s.startswith(old_s + "/"):
        return _slashes(new_root) + path_s[len(old_s) :]
    raise ResearchError(
        "USAGE_PATH_OUTSIDE_VAULT",
        f"{path} is not inside {old_root}",
        exit_code=2,
    )


def require_real_containment(root: Path, paths: dict[str, Path]) -> None:
    """Every path must stay inside `root` after symbolic links are followed.

    The registered strings stay lexical (a Windows or WSL drive spelling is only
    rebased); this runs on the paths of the root that was actually found.
    """
    base = root.resolve()
    for label, path in paths.items():
        real = path.resolve()
        if not is_under(real, base):
            raise ResearchError(
                "USAGE_PATH_OUTSIDE_VAULT",
                f"{label} {path} resolves to {real}, outside the vault root {base} "
                "(a symbolic link leaves the vault)",
                exit_code=2,
            )


def is_inside(path: str, root: str) -> bool:
    path_s, root_s = _slashes(os.path.abspath(path)), _slashes(os.path.abspath(root))
    return path_s == root_s or path_s.startswith(root_s + "/")


@dataclasses.dataclass
class ResolvedProject:
    entry: ProjectEntry
    vault_root: Path
    project_dir: Path
    images_dir: Path
    profile_note: Path
    path_note: str | None = None
    _research_dir_ready: bool = dataclasses.field(
        default=False, init=False, repr=False, compare=False
    )
    _research_dir_cached: Path | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )
    _research_prefix_cached: str | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )
    _discussions_dir_ready: bool = dataclasses.field(
        default=False, init=False, repr=False, compare=False
    )
    _discussions_dir_cached: Path | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )

    @property
    def research_dir(self) -> Path | None:
        if not self._research_dir_ready:
            if self.entry.layout == "split":
                from expnote.research.writeback import project_state_dir

                self._research_dir_cached = project_state_dir(self.entry.id)
            else:
                self._research_dir_cached = None
            self._research_dir_ready = True
        return self._research_dir_cached

    @property
    def index_id(self) -> str:
        if self.research_dir or self.entry.layout == "managed":
            import hashlib

            suffix = hashlib.sha256(self.entry.id.encode()).hexdigest()[:16]
            return f"{self.entry.vault_id}-split-{suffix}"
        return self.entry.vault_id

    @property
    def material_dir(self) -> Path:
        return self.research_dir or self.project_dir

    @property
    def discussions_dir(self) -> Path | None:
        """The configured external discussions root, or None (the default)."""
        if not self._discussions_dir_ready:
            value = self.entry.discussions_dir
            self._discussions_dir_cached = Path(value) if value else None
            self._discussions_dir_ready = True
        return self._discussions_dir_cached

    def logical_path(self, path: Path) -> str:
        external = self.discussions_dir
        if external and path.is_relative_to(external):
            return (DISCUSS_PREFIX / path.relative_to(external)).as_posix()
        rdir = self.research_dir
        if rdir and path.is_relative_to(rdir):
            prefix = self.project_dir.relative_to(self.vault_root)
            return (prefix / ".research" / path.relative_to(rdir)).as_posix()
        return path.relative_to(self.vault_root).as_posix()

    def physical_path(self, rel: str) -> Path:
        external = self.discussions_dir
        if external:
            discuss_prefix = DISCUSS_PREFIX.as_posix() + "/"
            if rel.startswith(discuss_prefix):
                return external / rel[len(discuss_prefix) :]
        rdir = self.research_dir
        if rdir:
            prefix = self._research_prefix_cached
            if prefix is None:
                prefix = self.logical_path(rdir) + "/"
                self._research_prefix_cached = prefix
            if rel.startswith(prefix):
                return rdir / rel[len(prefix) :]
        return self.vault_root / rel


def _candidate_roots(entry: ProjectEntry) -> list[str]:
    roots: list[str] = []
    for root in [entry.vault_root, *entry.vault_root_alternates]:
        for candidate in (root, convert_drive_path(root)):
            if candidate and candidate not in roots:
                roots.append(candidate)
    return roots


def user_vault_roots(entry: ProjectEntry) -> list[str]:
    """Every root that expnote must not be told to export into: the project's own and
    the vault it left, which is still the user's."""
    former = [
        path
        for root in entry.former_vault_roots
        for path in (root, convert_drive_path(root))
        if path
    ]
    return list(dict.fromkeys([*_candidate_roots(entry), *former]))


def revalidate(entry: ProjectEntry) -> ResolvedProject:
    """Find a vault root that exists and holds the project; first hit wins."""
    tried = []
    for index, root in enumerate(_candidate_roots(entry)):
        project_dir = Path(rebase(entry.project_dir, entry.vault_root, root))
        if entry.layout == "split":
            from expnote.research.writeback import project_state_dir

            state = project_state_dir(entry.id)
            profile_note, images_dir = state / "profile.md", state / "images"
        else:
            profile_note = Path(rebase(entry.profile_note, entry.vault_root, root))
            images_dir = Path(rebase(entry.images_dir, entry.vault_root, root))
        tried.append(root)
        if Path(root).is_dir() and project_dir.is_dir() and profile_note.is_file():
            inside = {"project directory": project_dir}
            if entry.layout != "split":
                inside |= {"images directory": images_dir, "profile note": profile_note}
            require_real_containment(Path(root), inside)
            note = (
                None
                if index == 0
                else f"using vault root {root} instead of {entry.vault_root}"
            )
            return ResolvedProject(
                entry,
                Path(root),
                project_dir,
                images_dir,
                profile_note,
                note,
            )
    if entry.detached:
        raise ResearchError(
            "CONTENT_UNAVAILABLE",
            f"the files of project {entry.id!r} are missing from expnote's own "
            f"storage ({entry.vault_root})",
            exit_code=6,
            remediation="restore them from a backup (`expnote backup pull`)",
            details={"tried": tried},
        )
    raise ResearchError(
        "VAULT_UNAVAILABLE",
        f"vault for project {entry.id!r} is not reachable (tried {', '.join(tried)})",
        exit_code=6,
        remediation=f"expnote project rebind {entry.id} --vault-root <path>",
        details={"tried": tried},
    )


@dataclasses.dataclass
class ProjectContext:
    resolved: ResolvedProject
    profile: Profile
    profile_sha256: str

    @property
    def entry(self) -> ProjectEntry:
        return self.resolved.entry


def select_entry(registry: Registry, project_id: str | None) -> ProjectEntry:
    chosen = project_id or registry.active_project
    if not chosen:
        raise ResearchError(
            "PROJECT_NOT_REGISTERED",
            "no project given and no active project is set",
            exit_code=3,
            remediation="expnote project register ... or expnote project use ID",
        )
    entry = registry.projects.get(chosen)
    if entry is None:
        raise ResearchError(
            "PROJECT_NOT_FOUND",
            f"project {chosen!r} is not registered",
            exit_code=3,
            remediation="expnote project list",
            details={"registered": sorted(registry.projects)},
        )
    return entry


def profile_or_raise(note: ProfileNote, expected_id: str | None) -> Profile:
    if not note.found:
        raise ResearchError(
            "PROFILE_NOT_FOUND",
            note.problems[0],
            exit_code=3,
            details={"problems": note.problems},
        )
    if note.profile is None:
        raise ResearchError(
            "PROFILE_INVALID",
            "profile note is invalid: " + "; ".join(note.problems),
            exit_code=6,
            details={"problems": note.problems},
        )
    if expected_id is not None and note.profile.project_id != expected_id:
        raise ResearchError(
            "PROFILE_INVALID",
            f"profile project_id {note.profile.project_id!r} does not match "
            f"registry id {expected_id!r}",
            exit_code=6,
        )
    return note.profile


def open_project(project_id: str | None = None) -> ProjectContext:
    registry = load_registry()
    entry = select_entry(registry, project_id)
    resolved = revalidate(entry)
    note = read_profile_note(resolved.profile_note)
    profile = profile_or_raise(note, entry.id)
    return ProjectContext(resolved, profile, note.sha256 or "")


def new_vault_id(registry: Registry, entry_id: str, vault_root: str) -> str:
    existing = registry.projects.get(entry_id)
    if existing and _slashes(existing.vault_root) == _slashes(vault_root):
        return existing.vault_id
    for other in registry.projects.values():
        if _slashes(other.vault_root) == _slashes(vault_root):
            return other.vault_id
    return str(uuid.uuid4())


def register_project(
    *,
    vault_root: Path,
    project_dir: Path,
    images_dir: Path,
    profile_note: Path,
    project_id: str | None = None,
    name: str | None = None,
    workspaces: list[str] | None = None,
    alternates: list[str] | None = None,
    quiet_window_seconds: int = 10,
    vault_id: str | None = None,
    layout: str = "vault",
    carrier: str = "file",
) -> tuple[dict, ResolvedProject]:
    """Bind a project to its vault and profile note (the note must exist).

    Shared by `project register` and `project init`. Returns the `data` block of
    the command and the resolved project.
    """
    root = str(vault_root.expanduser().absolute())
    paths = {
        "--project-dir": str(project_dir.expanduser().absolute()),
        "--images-dir": str(images_dir.expanduser().absolute()),
        "--profile-note": str(profile_note.expanduser().absolute()),
    }
    for option, value in paths.items():
        if layout == "split" and option in {"--profile-note", "--images-dir"}:
            continue
        if not is_inside(value, root):
            raise ResearchError(
                "USAGE_PATH_OUTSIDE_VAULT",
                f"{option} {value} lies outside --vault-root {root}",
                exit_code=2,
            )
        require_real_containment(Path(root), {option: Path(value)})
    note = read_profile_note(Path(paths["--profile-note"]))
    profile = profile_or_raise(note, project_id)
    registry = load_registry()
    entry_id = project_id or profile.project_id
    clean_alternates = list(alternates or [])
    for alt in clean_alternates:
        if not _ABSOLUTE_TEXT.match(alt):
            raise ResearchError(
                "USAGE_BAD_VALUE",
                f"--alternate {alt!r} must be an absolute path",
                exit_code=2,
            )
    entry = ProjectEntry(
        id=entry_id,
        name=name or Path(paths["--project-dir"]).name,
        vault_id=vault_id or new_vault_id(registry, entry_id, root),
        vault_root=root,
        vault_root_alternates=clean_alternates,
        project_dir=paths["--project-dir"],
        images_dir=paths["--images-dir"],
        profile_note=paths["--profile-note"],
        workspaces=list(workspaces or []),
        quiet_window_seconds=quiet_window_seconds,
        layout=layout,
        carrier=carrier,
        evidence_in_vault=layout == "split",
        results_in_vault=layout == "split",
        discussions_dir=(
            registry.projects[entry_id].discussions_dir
            if entry_id in registry.projects
            else ""
        ),
    )
    resolved = revalidate(entry)
    registry.projects[entry_id] = entry
    if registry.active_project is None:
        registry.active_project = entry_id
    save_registry(registry)
    data = {
        "project": entry_id,
        "absVaultRoot": str(resolved.vault_root),
        "absProjectDir": str(resolved.project_dir),
        "absImagesDir": str(resolved.images_dir),
        "absProfileNote": str(resolved.profile_note),
        "profileSha256": note.sha256,
        "workspaces": entry.workspaces,
        "profile": {"found": True, "parsed": True, "projectId": profile.project_id},
    }
    return data, resolved
