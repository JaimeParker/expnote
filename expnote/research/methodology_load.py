"""`methodology load` (spec 10.4): one YAML file, one batch of new records.

The file is checked whole before anything is written, and the whole load
runs in the one transaction of the write: an item that fails leaves no row
behind. It runs only on an adopted project: `supersedes`, `replaces`,
`basis` and `words.migrated` point at archive records.

A Ruling is always loaded `proposed`, with `proposed_in` empty (it belongs
to no topic), so a load never approves one. A decided Decision is loaded
`decided` with the standing of the old record it came from: the store keeps
that standing in `user_words(kind='migrated')`, never as the user's own
words, and only a Decision the user decided may carry it. An `open` Decision
still needs two options; a `decided` one may have one, since old records
often kept only the chosen option.

The file's `key`s become `record_aliases` rows (`load:<sha256[:12]>:<key>`)
for Rulings, Decisions, Questions and Risks, and a marker in `meta` holds
what a record row cannot (working agreements, terms, links, sources) plus
the file's full sha256. So loading the same file again skips everything it
made and returns the same ids; `--apply` writes nothing the second time. A
different file whose digest only shares the first 12 characters is not a
replay: its alias names already exist, and the load is refused whole. Any
other file on a store that holds a load marker is refused too
(LOAD_ALREADY_DONE) unless the caller allows a second load.
"""

from __future__ import annotations

import hashlib
import json
import re

from expnote.research import discuss_cli, methodology_adopt
from expnote.research import methodology_store as ms
from expnote.research.errors import ResearchError
from expnote.research.glossary import term_key
from expnote.research.methodology_plan import add_context_link

SECTIONS = (
    "rulings",
    "decisions",
    "questions",
    "risks",
    "agreements",
    "glossary",
    "links",
)
RECORD_SECTIONS = ("rulings", "decisions", "questions", "risks")
COUNTS = SECTIONS + ("sources",)
KEY_RE = re.compile(r"[A-Za-z0-9_-]+")
WORDS_KINDS = ("quote", "choice", "migrated")

# The keys each section takes: required and optional. `key` is required for a
# record (its alias names it), optional for an agreement or a term.
FIELDS = {
    "rulings": (
        {"key", "set", "title", "text"},
        {"reason", "supersedes", "sources"},
    ),
    "decisions": (
        {"key", "title", "question", "options"},
        {
            "recommend",
            "chosen",
            "decided_by",
            "words",
            "method_ref",
            "reasons",
            "provenance",
            "supersedes",
            "depends_on",
            "sources",
        },
    ),
    "questions": ({"key", "text"}, {"supersedes", "depends_on", "sources"}),
    "risks": (
        {"key", "statement", "fallback"},
        {"supersedes", "depends_on", "sources"},
    ),
    "agreements": (
        {"text"},
        {"key", "status", "note", "words", "replaces"},
    ),
    "glossary": (
        {"term", "definition"},
        {"key", "aliases", "basis", "words"},
    ),
    "links": ({"src", "rel", "dst"}, {"note"}),
}
OPTION_FIELDS = ({"label", "text"}, {"description"})
WORD_FIELDS = {"quote": set(), "choice": set(), "migrated": {"archive", "standing"}}
# The fields of a `sources` entry (`source add`'s keys, both spellings), and
# the types each takes before the store is asked to read the target.
SOURCE_KEYS = frozenset(
    {
        "kind",
        "target",
        "plan_part",
        "planPart",
        "version",
        "version_seq",
        "anchor",
        "title",
        "citation",
        "library",
        "vault_root",
        "vaultRoot",
        "location",
        "provider",
        "note",
    }
)
SOURCE_TEXT_FIELDS = (
    "target",
    "anchor",
    "plan_part",
    "planPart",
    "title",
    "citation",
    "library",
    "vault_root",
    "vaultRoot",
    "location",
    "provider",
    "note",
)
SOURCE_VERSION_FIELDS = ("version", "version_seq")


def _usage(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(
        code,
        message,
        exit_code=2,
        remediation=remediation or "see docs/guides/discussion-agent-guide.md",
    )


def _not_found(message):
    return ResearchError(
        "ADDRESS_NOT_FOUND",
        message,
        exit_code=3,
        remediation="name a record of this store; old ids resolve after "
        "`methodology adopt`",
    )


def not_adopted():
    return ResearchError(
        "NOT_ADOPTED",
        "`methodology load` runs after the project is adopted into the new model",
        exit_code=5,
        remediation="run `expnote methodology adopt --quote '<the user's words>' "
        "--apply` first: a load points at archive records",
    )


def _fields(where, body, required, optional):
    if not isinstance(body, dict):
        raise _usage(f"{where} is a mapping")
    missing = sorted(required - set(body), key=str)
    unknown = sorted(set(body) - required - optional, key=str)
    if missing or unknown:
        parts = [f"missing {missing}"] if missing else []
        parts += [f"unknown {unknown}"] if unknown else []
        raise _usage(
            f"{where}: {'; '.join(parts)}",
            f"{where} takes {sorted(required)}"
            + (f" and optionally {sorted(optional)}" if optional else ""),
            code="USAGE_UNKNOWN_KEY" if unknown else "USAGE_MISSING_OPTION",
        )
    return body


def _text(value, what):
    if not isinstance(value, str) or not value.strip():
        raise _usage(f"{what} is a non-empty string")
    return value.strip()


def _line(value, what):
    """The text as a single line, as `records` stores a heading."""
    return " ".join(_text(value, what).split())


def _walk(value, where, active=None):
    """The file as text a row can hold: every mapping key a string, no
    container reachable from itself (a YAML anchor cycle), and no lone
    surrogate (it is not UTF-8 text). Each is a typed error, not a
    TypeError, RecursionError or traceback when the row is written."""
    if active is None:
        active = set()
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise _usage(
                f"{where}: the text is not UTF-8 (an unpaired surrogate)",
                "remove the escape from the file",
                code="USAGE_BAD_TEXT",
            ) from None
        return
    if isinstance(value, list):
        if id(value) in active:
            raise _usage(
                f"{where}: the file refers to itself (a YAML alias cycle)",
                "write the repeated section out instead of aliasing it",
            )
        active.add(id(value))
        try:
            for n, item in enumerate(value):
                _walk(item, f"{where}[{n}]", active)
        finally:
            active.discard(id(value))
        return
    if isinstance(value, dict):
        if id(value) in active:
            raise _usage(
                f"{where}: the file refers to itself (a YAML alias cycle)",
                "write the repeated section out instead of aliasing it",
            )
        active.add(id(value))
        try:
            for name, item in value.items():
                if not isinstance(name, str):
                    raise _usage(
                        f"{where}: every key is text, not {type(name).__name__}",
                        "quote the key in the file",
                    )
                _walk(name, f"{where}.<key>", active)
                _walk(item, f"{where}.{name}", active)
        finally:
            active.discard(id(value))


def _words_shape(words, where, *, migrated_ok=True):
    """Exactly one of quote, choice, migrated, and the shape of each.

    `migrated` is the standing of an old record, which only a Decision the
    user decided can carry: an agreement or a term rests on the user's own
    quote or choice (a term may rest on an archive record's basis instead).
    """
    _fields(where, words, set(), {"quote", "choice", "migrated", "said_at"})
    given = [kind for kind in WORDS_KINDS if words.get(kind) is not None]
    if len(given) != 1:
        raise _usage(
            f"{where} is exactly one of quote, choice or migrated, not {given}",
            "a quote is the user's sentence; a choice is the dialog they "
            "answered; migrated points at the archive record the standing "
            "came from",
        )
    kind = given[0]
    value = words[kind]
    if kind == "migrated" and not migrated_ok:
        raise _usage(
            f"{where}.migrated is the standing of an old Decision, not words the "
            "user gave here",
            "give quote or choice: a standing is never the user's own words for "
            "an agreement or a term",
        )
    if kind == "quote":
        _text(value, f"{where}.quote")
    elif kind == "choice":
        if not isinstance(value, dict):
            raise _usage(f"{where}.choice is the dialog as a mapping")
        if value.get("shown") is None:
            raise _usage(
                f"{where}.choice lists the options the dialog showed",
                "give shown: [{label, description?, act}, ...] as the user saw "
                "them; the store checks the choice against them",
            )
        ms.relayed_words(choice=value, relayed_by="agent:load-check")
    else:
        _fields(f"{where}.migrated", value, {"archive", "standing"}, {"said_at"})
        _text(value["archive"], f"{where}.migrated.archive")
        _text(value["standing"], f"{where}.migrated.standing")
        inner = value.get("said_at")
        outer = words.get("said_at")
        if inner is not None:
            _text(inner, f"{where}.migrated.said_at")
        if outer is not None:
            _text(outer, f"{where}.said_at")
        if inner is not None and outer is not None and inner.strip() != outer.strip():
            raise _usage(
                f"{where}: said_at is given twice, with different dates "
                f"({inner!r} and {outer!r})",
                "give the date once, inside migrated or beside it",
            )
    if words.get("said_at") is not None and kind != "migrated":
        _text(words["said_at"], f"{where}.said_at")


def _names(values, where):
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        raise _usage(f"{where} is an id, a key, or a list of them")
    for n, value in enumerate(values):
        if not isinstance(value, str) or not value.strip():
            raise _usage(f"{where}[{n}] is an id or a key")
    return [value.strip() for value in values]


def _label(value):
    """An option's label as it is stored and matched: one line, stripped."""
    return " ".join(value.strip().split())


def _norm(value):
    """Text for comparing labels and option texts: case- and space-insensitive."""
    return _label(value).casefold()


def _options_shape(options, where):
    """{normalized label: the option's text}, for the whole file's checks."""
    if not isinstance(options, list) or not options:
        raise _usage(f"{where} is a list with at least one option")
    labels = {}
    for n, option in enumerate(options):
        _fields(f"{where}[{n}]", option, *OPTION_FIELDS)
        label = _label(_text(option["label"], f"{where}[{n}].label"))
        text = _text(option["text"], f"{where}[{n}].text")
        if _norm(label) in labels:
            raise _usage(f"{where}: two options have the label {label!r}")
        labels[_norm(label)] = text
        if option.get("description") is not None:
            _text(option["description"], f"{where}[{n}].description")
    return labels


def _choice_names_its_option(words, label, text, where):
    """A choice that decides this Decision shows the option it picked, not
    another option's text under its label (CHOICE_TEXT_MISMATCH)."""
    choice = words.get("choice")
    if choice is None:
        return
    relayed = ms.relayed_words(choice=choice, relayed_by="agent:load-check")
    wanted = _norm(label)
    for item in relayed.selected:
        if _norm(item["label"]) != wanted:
            continue
        shown = next(
            (
                entry
                for entry in relayed.shown or ()
                if _norm(entry.get("label") or "") == wanted
            ),
            None,
        )
        if shown is None:
            continue
        shown_text = _norm(shown.get("description") or "")
        if not shown_text or shown_text == _norm(shown.get("label") or ""):
            continue
        asked = _norm(text)
        if asked and (asked in shown_text or shown_text in asked):
            continue
        raise ResearchError(
            "CHOICE_TEXT_MISMATCH",
            f"{where}: the dialog showed option {label!r} as "
            f"{shown.get('description')!r}, which is not this option's text",
            exit_code=7,
            remediation="relay the option text the user saw for that label; a "
            "choice names the option it picked by its own text",
        )


def _sources_shape(sources, where):
    """Every `sources` entry and each field's type, before the store reads a
    target: a null kind or a list where text goes is a usage error, not a
    traceback from source creation."""
    if sources is None:
        return
    if not isinstance(sources, list):
        raise _usage(f"{where} is a list of source mappings")
    for n, source in enumerate(sources):
        at = f"{where}[{n}]"
        if not isinstance(source, dict):
            raise _usage(f"{at} is a source mapping")
        unknown = sorted(set(source) - SOURCE_KEYS, key=str)
        if unknown:
            raise _usage(
                f"{at}: unknown source keys {unknown}",
                f"a source's keys are {sorted(SOURCE_KEYS)}",
                code="USAGE_UNKNOWN_KEY",
            )
        if source.get("kind") is None or source.get("target") is None:
            raise _usage(f"{at} names the source's kind and target")
        _text(source["kind"], f"{at}.kind")
        for name in SOURCE_TEXT_FIELDS:
            if source.get(name) is not None:
                _text(source[name], f"{at}.{name}")
        for name in SOURCE_VERSION_FIELDS:
            value = source.get(name)
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool)
            ):
                raise _usage(f"{at}.{name} is an integer (a document's version)")


def check_file(payload):
    """The shapes of the whole file, before a single row is written.

    Unknown top-level keys, a duplicate `key`, an item of the wrong shape, a
    decision with one option while it is open, and a decided decision
    without the user's words (`decided_by: user`) or the published method it
    followed (`agent-default`) are refused here, as a whole.
    """
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        raise _usage("a load file is a mapping of sections")
    # Every key is text, no alias cycle, no lone surrogate: the checks below
    # may sort and walk the file freely.
    _walk(payload, "the file")
    unknown = sorted(set(payload) - set(SECTIONS), key=str)
    if unknown:
        raise _usage(
            f"unknown top-level keys {unknown}",
            f"a load file holds {list(SECTIONS)}",
            code="USAGE_UNKNOWN_KEY",
        )
    for name in SECTIONS:
        if not isinstance(payload.get(name, []), list):
            raise _usage(f"{name} is a list")
    keys = set()

    def name_key(item, where, required):
        if "key" in item:
            name = item["key"]
            if not isinstance(name, str) or not KEY_RE.fullmatch(name):
                raise _usage(f"{where}: key is a name of letters, digits, _ and -")
            if name in keys:
                raise _usage(f"{where}: the key {name!r} is used twice")
            keys.add(name)
            return name
        if required:
            raise _usage(
                f"{where} carries a key",
                "every Ruling, Decision, Question and Risk has `key: <name>`, "
                "so a second run of the same file skips it",
                code="USAGE_MISSING_OPTION",
            )
        return None

    for n, item in enumerate(payload.get("rulings", [])):
        where = f"rulings[{n}]"
        _fields(where, item, *FIELDS["rulings"])
        name_key(item, where, True)
        if item["set"] not in ms.RULING_SETS:
            raise _usage(f"{where}.set is one of {', '.join(ms.RULING_SETS)}")
        _line(item["title"], f"{where}.title")
        _text(item["text"], f"{where}.text")
        if item.get("reason") is not None:
            _text(item["reason"], f"{where}.reason")
        _names(item.get("supersedes"), f"{where}.supersedes")
        _sources_shape(item.get("sources"), f"{where}.sources")

    for n, item in enumerate(payload.get("decisions", [])):
        where = f"decisions[{n}]"
        _fields(where, item, *FIELDS["decisions"])
        name_key(item, where, True)
        _line(item["title"], f"{where}.title")
        _text(item["question"], f"{where}.question")
        labels = _options_shape(item["options"], f"{where}.options")
        for label in _names(item.get("recommend"), f"{where}.recommend"):
            if _norm(label) not in labels:
                raise _usage(f"{where}.recommend names no option {label!r}")
        chosen = item.get("chosen")
        if chosen is None:
            for field in ("decided_by", "words", "method_ref"):
                if field in item:
                    raise _usage(
                        f"{where}: {field} goes with chosen",
                        "an open Decision is not decided: leave chosen, "
                        "decided_by, words and method_ref out",
                    )
            if len(labels) < 2:
                raise _usage(
                    f"{where}: an open Decision needs at least two options",
                    "add another option; a decided Decision may have one",
                )
        else:
            if not isinstance(chosen, str) or _norm(chosen) not in labels:
                raise _usage(f"{where}.chosen names no option {chosen!r}")
            decided_by = item.get("decided_by")
            if decided_by not in ("user", "agent-default"):
                raise _usage(
                    f"{where}.decided_by is user or agent-default when chosen is given"
                )
            if decided_by == "user":
                if item.get("words") is None:
                    raise _usage(
                        f"{where}.words is required for a Decision the user decided",
                        "give the standing of the old record: words: "
                        "{migrated: {archive: <id>, standing: '<label>'}}, or a "
                        "quote/choice",
                    )
                if "method_ref" in item:
                    raise _usage(
                        f"{where}: method_ref is for decided_by: agent-default",
                        "a Decision the user decided rests on the user's words",
                    )
            else:
                if not item.get("method_ref"):
                    raise _usage(
                        f"{where}.method_ref is required for agent-default",
                        "name the published method that was followed",
                    )
                if "words" in item:
                    raise _usage(
                        f"{where}: words go with decided_by: user",
                        "an agent-default Decision has no words of the user",
                    )
        for field in ("method_ref", "reasons", "provenance"):
            if item.get(field) is not None:
                _text(item[field], f"{where}.{field}")
        if item.get("words") is not None:
            _words_shape(item["words"], f"{where}.words")
            if chosen is not None:
                _choice_names_its_option(
                    item["words"],
                    _label(chosen),
                    labels[_norm(chosen)],
                    f"{where}.words",
                )
        _names(item.get("supersedes"), f"{where}.supersedes")
        _names(item.get("depends_on"), f"{where}.depends_on")
        _sources_shape(item.get("sources"), f"{where}.sources")

    for section, text_field in (("questions", "text"), ("risks", "statement")):
        for n, item in enumerate(payload.get(section, [])):
            where = f"{section}[{n}]"
            _fields(where, item, *FIELDS[section])
            name_key(item, where, True)
            _text(item[text_field], f"{where}.{text_field}")
            if section == "risks":
                _text(item["fallback"], f"{where}.fallback")
            _names(item.get("supersedes"), f"{where}.supersedes")
            _names(item.get("depends_on"), f"{where}.depends_on")
            _sources_shape(item.get("sources"), f"{where}.sources")

    for n, item in enumerate(payload.get("agreements", [])):
        where = f"agreements[{n}]"
        _fields(where, item, *FIELDS["agreements"])
        name_key(item, where, False)
        _text(item["text"], f"{where}.text")
        status = item.get("status", "proposed")
        if status not in ("proposed", "agreed"):
            raise _usage(f"{where}.status is proposed or agreed")
        if status == "agreed" and item.get("words") is None:
            raise _usage(
                f"{where}: an agreed agreement rests on the user's words",
                "give words: {quote: ...} or {choice: ...}; without them the "
                "agreement is your proposal (status: proposed)",
            )
        if status == "proposed" and item.get("words") is not None:
            raise _usage(
                f"{where}: words go with status: agreed",
                "an agreement you propose has no words of the user",
            )
        if item.get("note") is not None:
            _text(item["note"], f"{where}.note")
        if item.get("words") is not None:
            _words_shape(item["words"], f"{where}.words", migrated_ok=False)
        _names(item.get("replaces"), f"{where}.replaces")

    for n, item in enumerate(payload.get("glossary", [])):
        where = f"glossary[{n}]"
        _fields(where, item, *FIELDS["glossary"])
        name_key(item, where, False)
        _text(item["term"], f"{where}.term")
        _text(item["definition"], f"{where}.definition")
        aliases = item.get("aliases")
        if aliases is not None:
            if not isinstance(aliases, list):
                raise _usage(f"{where}.aliases is a list of strings")
            for alias in aliases:
                _text(alias, f"{where}.aliases")
        if item.get("basis") is not None:
            _text(item["basis"], f"{where}.basis")
            if item.get("words") is not None:
                raise _usage(
                    f"{where}: basis and words are alternatives",
                    "a term agreed on an archive record's basis takes basis; "
                    "one on the user's words here takes quote or choice",
                )
        if item.get("words") is not None:
            _words_shape(item["words"], f"{where}.words", migrated_ok=False)

    for n, link in enumerate(payload.get("links", [])):
        where = f"links[{n}]"
        if isinstance(link, list):
            if len(link) != 3 or not all(
                isinstance(part, str) and part.strip() for part in link
            ):
                raise _usage(f"{where} is [SRC, REL, DST]")
            if link[1] not in ms.RELS:
                raise _usage(f"{where}.rel is one of {', '.join(ms.RELS)}")
        else:
            _fields(where, link, *FIELDS["links"])
            _text(link["src"], f"{where}.src")
            _text(link["dst"], f"{where}.dst")
            if link["rel"] not in ms.RELS:
                raise _usage(f"{where}.rel is one of {', '.join(ms.RELS)}")
            if link.get("note") is not None:
                _text(link["note"], f"{where}.note")


def _read(path):
    """(payload, sha256 of the file's bytes); the safe file options of C4."""
    import yaml

    raw = discuss_cli._bytes(path)
    text = discuss_cli._utf8(raw, path)
    try:
        payload = yaml.load(text, Loader=discuss_cli._unique_key_loader(path))
    except yaml.YAMLError as error:
        raise _usage(
            f"invalid YAML in {path}: {error}",
            "use YAML block scalars (|) for text with backslashes or colons",
        ) from None
    return payload, hashlib.sha256(raw).hexdigest()


def read(path):
    """(payload, full sha256) of a file whose whole shape checked out.

    Nothing is opened for writing here: a file that fails its own checks
    reports that first, and only then does the command look at the project.
    """
    payload, sha = _read(path)
    check_file(payload)
    return payload, sha


def adopted_read_only(project):
    """Whether `project` is adopted, without creating its store.

    A project whose `annotations.sqlite` does not exist has no `adoptions`
    row: the file is not created to find that out.
    """
    from expnote.research import annotation_store
    from expnote.research.registry import open_project

    context = open_project(project)
    with annotation_store.AnnotationStore.open_for_preview(context.entry.id) as store:
        return methodology_adopt.adopted(store)


class _Keys:
    """`key` -> record id, for the whole file (all sections share one name
    space). A reference is a `key` of this file (`d1`) or a record id
    (`DSN-0001`, `DQ-0001`); `@d1` must be a key of this file."""

    def __init__(self):
        self.ids = {}

    def register(self, name, ident, where):
        if name is None:
            return
        if name in self.ids and self.ids[name] != ident:
            raise _usage(f"{where}: the key {name!r} is used twice")
        self.ids[name] = ident

    def one(self, value, where):
        if not isinstance(value, str) or not value.strip():
            raise _usage(f"{where} is an id or a key")
        value = value.strip()
        name = value[1:] if value.startswith("@") else value
        if name in self.ids:
            return self.ids[name]
        if value.startswith("@"):
            raise _usage(
                f"{where}: {value} names no record made in this file",
                "give the record `key: <name>`, or name an existing id",
                code="USAGE_BAD_REF",
            )
        return value

    def many(self, values, where):
        return [self.one(value, where) for value in _names(values, where)]


def _archive(store, ident, where):
    """`ident` must be an archive record (supersedes, replaces, basis and
    migrated words all point at the old records)."""
    kind = ms._kind(store, ident)
    if kind != "archive":
        raise _usage(
            f"{where}: {ident} is a {kind}, not an archived record",
            "point at an old record the archive holds (after `methodology adopt`)",
        )
    return ident


def _migrated_words(store, words, actor, where, said_at=None):
    """The standing of an old record, stored as `user_words(kind='migrated')`.

    It is never the user's own words: the row holds no text, only the archive
    record and its standing verbatim; the pages show it as `migrated: ...`.
    `said_at` is the date the standing names (inside `migrated` or beside it).
    """
    _archive(store, words["archive"], where)
    at = ms.now_iso()
    cur = store.conn.execute(
        "INSERT INTO user_words(kind, archive_ref, standing, said_at, relayed_by, "
        "recorded_at) VALUES('migrated',?,?,?,?,?)",
        (
            words["archive"],
            words["standing"],
            said_at,
            "migration",
            at,
        ),
    )
    return cur.lastrowid


def _user_words(store, words, actor, where):
    """(words_id of a migrated row, Words) for the file's `words`."""
    kind = next(k for k in WORDS_KINDS if words.get(k) is not None)
    if kind == "migrated":
        migrated = words["migrated"]
        said_at = migrated.get("said_at")
        if said_at is None:
            said_at = words.get("said_at")
        return _migrated_words(store, migrated, actor, where, said_at), None
    said_at = words.get("said_at")
    if kind == "quote":
        return None, ms.quoted(words["quote"], relayed_by=actor, said_at=said_at)
    choice = dict(words["choice"])
    if said_at is not None and choice.get("said_at") is None:
        choice["said_at"] = said_at
    return None, ms.relayed_words(choice=choice, relayed_by=actor)


def _ruling(store, actor, item):
    """A Ruling with its `create` text pending; `proposed_in` stays empty.

    `propose_ruling` requires a topic or document to propose in (16 item 11);
    a load is not a proposal in a discussion, so the same rows are written
    here with no `proposed_in`. Nothing here can approve the text.
    """
    rec_id = ms._new_record(store, "ruling", item["title"], actor)
    ordinal = store.conn.execute(
        "SELECT COALESCE(MAX(ordinal),0)+1 FROM rulings WHERE set_key=?",
        (item["set"],),
    ).fetchone()[0]
    store.conn.execute(
        "INSERT INTO rulings(rec_id, set_key, ordinal, title) VALUES(?,?,?,?)",
        (rec_id, item["set"], ordinal, _line(item["title"], "the ruling's title")),
    )
    ms._event(
        store,
        rec_id,
        "create",
        actor,
        after=ms._row(store, "rulings", rec_id, "ruling"),
    )
    ms._propose_text(
        store,
        rec_id,
        "create",
        item["text"],
        item.get("reason", ""),
        actor,
        None,
        None,
    )
    return rec_id


def _decision(store, actor, item):
    """(rec_id, chosen option label or None) of a Decision, created open.

    Labels are stored as one stripped line, so `label: " a "`, `chosen: a`
    and `recommend: A` name the same option.
    """
    recommended = {_norm(name) for name in _names(item.get("recommend"), "recommend")}
    by_label = {
        _norm(option["label"]): _label(option["label"]) for option in item["options"]
    }
    options = [
        {
            "label": _label(option["label"]),
            "text": option["text"],
            "description": option.get("description") or "",
            "recommended": _norm(option["label"]) in recommended,
        }
        for option in item["options"]
    ]
    rec_id = ms.new_decision(
        store,
        title=item["title"],
        question=item["question"],
        options=options,
        by=actor,
        allow_single=True,
        reasons=item.get("reasons", ""),
    )
    if item.get("provenance"):
        store.conn.execute(
            "UPDATE method_decisions SET provenance=? WHERE rec_id=?",
            (item["provenance"], rec_id),
        )
    chosen = item.get("chosen")
    return rec_id, None if chosen is None else by_label[_norm(chosen)]


def _decide(store, actor, rec_id, item, chosen, where):
    reasons = item.get("reasons", "")
    if item["decided_by"] == "agent-default":
        ms.default_decision(
            store,
            rec_id,
            chosen,
            method_ref=item["method_ref"],
            reasons=reasons,
            by=actor,
        )
        return
    words_id, said = _user_words(store, item["words"], actor, f"{where}.words")
    if said is not None:
        ms.answer_decision(store, rec_id, chosen, by=said, reasons=reasons)
        return
    # The standing of an old record: the user's answer as the archive tells it.
    ms._decide(
        store,
        rec_id,
        chosen,
        "user",
        "decided",
        actor,
        words_id=words_id,
        reasons=reasons,
        action="answer",
    )


def _agreement(store, actor, item, where):
    """A working agreement; the id it got.

    A proposed agreement is the agent's; an agreed one rests on the user's
    own quote or choice here (`migrated` is refused for it), so an agent's
    wording is never stored as the user's agreement.
    """
    text = item["text"]
    note = item.get("note", "")
    replaces = _names(item.get("replaces"), f"{where}.replaces")
    if item.get("status", "proposed") == "proposed":
        made = ms.propose_agreement(
            store, text=text, by=actor, note=note, replaces=replaces
        )
        return made["wa_id"]
    _words_id, said = _user_words(store, item["words"], actor, f"{where}.words")
    made = ms.propose_agreement(store, text=text, by=said, note=note, replaces=replaces)
    return made["wa_id"]


def _term(store, actor, item, where):
    """A term's id: without basis or words it is the agent's proposal (out of
    force until the user agrees); on the user's words here it is agreed at
    once; on an archive record's basis it is agreed, relayed, with that
    record as its basis."""
    basis = item.get("basis")
    if basis is not None:
        _archive(store, basis, f"{where}.basis")
    words = item.get("words")
    if basis is None and words is None:
        row = ms.propose_term(
            store,
            term=item["term"],
            definition=item["definition"],
            aliases=item.get("aliases") or (),
            by=actor,
        )
        return row["id"]
    if words is not None:
        _words_id, said = _user_words(store, words, actor, f"{where}.words")
        row = ms.propose_term(
            store,
            term=item["term"],
            definition=item["definition"],
            aliases=item.get("aliases") or (),
            by=said,
        )
        return row["id"]
    return _term_rows(store, item, basis)


def _term_rows(store, item, basis_id):
    """The rows of an agreed term resting on an archive record's basis, with
    the checks a proposal gets (no live twin)."""
    term = " ".join(_text(item["term"], "the term").split())
    key = term_key(term)
    twin = store.conn.execute(
        "SELECT id, status FROM glossary_terms WHERE topic_id IS NULL AND "
        "term_key=? AND status!='retired'",
        (key,),
    ).fetchone()
    if twin is not None:
        raise ResearchError(
            "CONFLICT",
            f"the term {term!r} is already {twin[1]} as {twin[0]}",
            exit_code=5,
            remediation="agree to or retire that entry instead",
        )
    number = (
        store.conn.execute(
            "SELECT COALESCE(MAX(number),0) FROM glossary_terms"
        ).fetchone()[0]
        + 1
    )
    term_id = f"TERM-{number:04d}"
    at = ms.now_iso()
    aliases = [" ".join(alias.split()) for alias in item.get("aliases") or ()]
    store.conn.execute(
        "INSERT INTO glossary_terms(number, id, topic_id, term, term_key, "
        "definition, aliases_json, status, proposed_by, agreed_by, basis_id, "
        "basis_quote, user_rev, created_at, updated_at, agreed_at, words_id) "
        "VALUES(?,?,NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            number,
            term_id,
            term,
            key,
            item["definition"],
            json.dumps(aliases, ensure_ascii=False),
            "agreed",
            "user",
            "relayed",
            basis_id,
            None,
            store.next_user_rev(),
            at,
            at,
            at,
            None,  # words_id: an agreed term on a basis carries no words
        ),
    )
    return term_id


def _add_sources(store, context, actor, rec_id, specs, *, refresh=True):
    """The source references of one record, read the way `source add` reads
    them; the ids created. `refresh` is False in a dry run, which reads the
    research index as it is and never rebuilds it."""
    from expnote.research import methodology_cli as cli

    if not specs:
        return []
    given = [cli._source_spec(dict(spec), context) for spec in specs]
    needed = any(spec.get("kind") == "plan-material" for spec in given)
    with cli._materials(context, needed, refresh=refresh) as resolve:
        made = []
        for options in given:
            if resolve is not None:
                options["resolve_plan_material"] = resolve
            row = ms.add_source(store, rec_id, by=actor, **options)
            made.append(row["ref_id"])
        return made


def _replay(marker, sha12):
    counts = marker["counts"]
    return {
        "load": sha12,
        "sha256": marker["sha256"],
        "keys": marker["keys"],
        "links": marker["links"],
        "sources": marker["sources"],
        "created": {name: 0 for name in COUNTS},
        "skipped": {name: counts.get(name, 0) for name in COUNTS},
        "alreadyLoaded": True,
    }


def apply(store, context, payload, sha, agent, *, dry_run=False, allow_second=False):
    """Load a checked file on this store, written in one transaction.

    The second run of the same file (the same full sha256) writes nothing and
    returns the ids of the first run. A file with another sha256 on a store
    that holds a load marker is refused (LOAD_ALREADY_DONE: it would load
    every record a second time) unless `allow_second`. `dry_run` reads
    plan-material sources against the research index as it is (it never
    refreshes it).
    """
    if not methodology_adopt.adopted(store):
        raise not_adopted()
    sha12 = sha[:12]
    marker_key = f"load:{sha12}"
    marker_raw = store.meta_get(marker_key)
    if marker_raw is not None:
        marker = json.loads(marker_raw)
        if marker.get("sha256") == sha:
            return _replay(marker, sha12)
        raise ResearchError(
            "CONFLICT",
            f"this store already holds another load file whose sha256 starts "
            f"with {sha12}",
            exit_code=5,
            remediation="give the file another name; its full sha256 must match "
            "the one loaded before, not only its first 12 characters",
            details={"loaded": marker.get("sha256"), "file": sha},
        )
    earlier = [
        json.loads(row[1]).get("sha256")
        for row in store.conn.execute(
            "SELECT key, value FROM meta WHERE key LIKE 'load:%' ORDER BY key"
        )
    ]
    if earlier and not allow_second:
        raise ResearchError(
            "LOAD_ALREADY_DONE",
            f"this store already holds a load of another file ({len(earlier)} "
            "so far); loading this one would create every record a second time",
            exit_code=5,
            remediation="record only the changes with the `methodology` write "
            "commands, or pass --allow-second-load when this file holds records "
            "that are not in the first one",
            details={"loaded": earlier, "file": sha},
        )

    actor = agent
    keys = _Keys()
    created = {name: 0 for name in COUNTS}
    links_made = []
    source_jobs = []
    pending_links = []
    to_decide = []

    def alias(name, rec_id, where):
        keys.register(name, rec_id, where)
        # A strict insert: an alias of this file that already names another
        # record is a conflict that rolls the whole load back, not a skip.
        store.conn.execute(
            "INSERT INTO record_aliases(alias, rec_id) VALUES(?,?)",
            (f"{marker_key}:{name}", rec_id),
        )

    def supersedes(rec_id, item, where):
        for old in _names(item.get("supersedes"), f"{where}.supersedes"):
            made_to = keys.one(old, f"{where}.supersedes")
            if made_to in keys.ids.values():
                raise _usage(
                    f"{where}.supersedes: {old} is a record made in this file; a "
                    "supersedes link points at an archive record",
                    "name the old record the archive holds",
                )
            _archive(store, made_to, f"{where}.supersedes")
            ms._link(store, rec_id, "supersedes", made_to, actor)
            links_made.append([rec_id, "supersedes", made_to])

    # Rulings: proposed, with their pending text and the archive they merge.
    for n, item in enumerate(payload.get("rulings", [])):
        where = f"rulings[{n}]"
        rec_id = _ruling(store, actor, item)
        supersedes(rec_id, item, where)
        alias(item["key"], rec_id, where)
        source_jobs.append((rec_id, item.get("sources"), where))
        created["rulings"] += 1

    # Decisions, Questions and Risks first as records; their links and the
    # deciding come after, so `depends-on` may name a `key` further down.
    for n, item in enumerate(payload.get("decisions", [])):
        where = f"decisions[{n}]"
        rec_id, chosen = _decision(store, actor, item)
        supersedes(rec_id, item, where)
        pending_links.extend(
            (rec_id, value, f"{where}.depends_on")
            for value in _names(item.get("depends_on"), f"{where}.depends_on")
        )
        if chosen is not None:
            to_decide.append((rec_id, item, chosen, where))
        alias(item["key"], rec_id, where)
        source_jobs.append((rec_id, item.get("sources"), where))
        created["decisions"] += 1

    for n, item in enumerate(payload.get("questions", [])):
        where = f"questions[{n}]"
        rec_id = ms.new_question(store, text=item["text"], by=actor)
        supersedes(rec_id, item, where)
        pending_links.extend(
            (rec_id, value, f"{where}.depends_on")
            for value in _names(item.get("depends_on"), f"{where}.depends_on")
        )
        alias(item["key"], rec_id, where)
        source_jobs.append((rec_id, item.get("sources"), where))
        created["questions"] += 1

    for n, item in enumerate(payload.get("risks", [])):
        where = f"risks[{n}]"
        rec_id = ms.add_risk(
            store, statement=item["statement"], fallback=item["fallback"], by=actor
        )
        supersedes(rec_id, item, where)
        pending_links.extend(
            (rec_id, value, f"{where}.depends_on")
            for value in _names(item.get("depends_on"), f"{where}.depends_on")
        )
        alias(item["key"], rec_id, where)
        source_jobs.append((rec_id, item.get("sources"), where))
        created["risks"] += 1

    # Every key of the file exists now: the links name them, in file order.
    for rec_id, value, where in pending_links:
        made_to = keys.one(value, where)
        ms.add_link(store, rec_id, "depends-on", made_to, by=actor)
        links_made.append([rec_id, "depends-on", made_to])
    for n, link in enumerate(payload.get("links", [])):
        where = f"links[{n}]"
        if isinstance(link, list):
            src, rel, dst, note = (*link, "")
        else:
            src = link["src"]
            rel = link["rel"]
            dst = link["dst"]
            note = link.get("note", "")
        made_from = keys.one(src, f"{where}.src")
        made_to = keys.one(dst, f"{where}.dst")
        if rel == "supersedes":
            # Whether declared on a record or here, a supersedes target is an
            # archive record: a live Decision or Ruling is not replaced by a
            # load.
            _archive(store, made_to, f"{where}.dst")
        add_context_link(
            store, context, made_from, rel, made_to, by=actor, note=note or "",
            refresh=not dry_run,
        )
        links_made.append([made_from, rel, made_to])
    created["links"] = len(links_made)

    # A decided Decision: the user's answer as the old record stood, or the
    # published method an agent followed.
    for rec_id, item, chosen, where in to_decide:
        _decide(store, actor, rec_id, item, chosen, where)

    for n, item in enumerate(payload.get("agreements", [])):
        where = f"agreements[{n}]"
        wa_id = _agreement(store, actor, item, where)
        keys.register(item.get("key") or f"agreement{n + 1}", wa_id, where)
        created["agreements"] += 1

    for n, item in enumerate(payload.get("glossary", [])):
        where = f"glossary[{n}]"
        term_id = _term(store, actor, item, where)
        keys.register(item.get("key") or f"glossary{n + 1}", term_id, where)
        created["glossary"] += 1

    sources = {}
    for rec_id, specs, _where in source_jobs:
        refs = _add_sources(store, context, actor, rec_id, specs, refresh=not dry_run)
        if refs:
            sources[rec_id] = refs
            created["sources"] += len(refs)

    marker = {
        "sha256": sha,
        "keys": keys.ids,
        "links": links_made,
        "sources": sources,
        "counts": created,
        "at": ms.now_iso(),
    }
    store.meta_set(marker_key, json.dumps(marker, ensure_ascii=False, sort_keys=True))
    return {
        "load": sha12,
        "sha256": sha,
        "keys": keys.ids,
        "links": links_made,
        "sources": sources,
        "created": created,
        "skipped": {name: 0 for name in COUNTS},
        "alreadyLoaded": False,
    }
