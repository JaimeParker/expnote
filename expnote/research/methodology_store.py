"""The methodology store: records, links, source references and their states.

Every function takes a project's AnnotationStore at schema 13 or later. A
write runs in its own transaction, or as a savepoint inside the caller's, and
fails with a ResearchError; a constraint the schema enforces is checked here
first, and anything the schema still refuses becomes `CONSTRAINT_VIOLATED`,
never a raw sqlite3 error.

Who acts. Every write takes `by`: an agent as the string "agent:<model>"
(the model in ASCII letters, digits, '.', '_' and '-'), or
the user as a `Words` built by `quoted` (the user's own sentence), `chosen`
(a terminal dialog: its question and the options the user picked) or
`clicked` (a button on the page). The names user, web and system are
reserved: as `by` or as the relaying agent, "agent:user", "agent:web",
"agent:system" (in any case, behind any number of `agent:` prefixes, and
compared after NFKC with zero-width characters removed) are refused
(`USAGE_BAD_ACTOR`); "web" relays only the page's words. The user's
words are stored in `user_words` and cited by the event of the change; an
agent's text (reasons, notes, proposed wording) is never stored there. A
transition the user alone may perform refuses an agent with
`USER_WORDS_REQUIRED`.

A terminal choice is checked here. Each option it selects is exactly one of
the options it shows, and carries no description or act that option was not
shown with (`CHOICE_MISMATCH`), and a selected description is stored as
the option showed it; a choice that lists no options is not stored. The
dialog's own `description` (beside its question) is stored as given. A
choice the user acts on lists the options shown, each with the `act` it
stands for as the transcribing agent declared it (stored verbatim in
`user_words.shown_json`); every option it selects must declare the act
performed (`CHOICE_MISMATCH` otherwise). The acts:

    approve_ruling approve        reject_ruling reject
    withdraw_ruling_text withdraw propose_ruling propose
    amend_ruling amend            retire_ruling retire
    answer_decision <the option's label> (deciding, keeping or changing)
    reopen_decision reopen        withdraw_decision withdraw
    new_decision create           add_option option-add
    add_link link-add             remove_link link-remove
    add_source source-add         refresh_source source-refresh
    remove_source source-remove
    new_question create           convert_question convert
    drop_question drop            reopen_question reopen
    clear_no_consequence no-consequence-clear
    retract_finding retract
    add_risk create               retire_risk retire
    reopen_risk reopen
    propose_agreement add         approve_agreement approve
    retire_agreement retire (an agreed one) or reject (a proposed one)
    propose_term add              agree_term agree
    retire_term retire (an agreed one) or reject (a proposed one)
    close_round close

A choice that approves a Ruling text, agrees to a term or approves an
agreement shows that text (the term's definition) whole in its question, its
description, an option's description or an option's label
(`CHOICE_TEXT_MISMATCH`); one that approves a merging Ruling also names there
each Ruling the merge retires. A choice is bound to what it acts on, in the
same dialog texts (`CHOICE_TEXT_MISMATCH` otherwise):

    an act on an existing record (answer, reopen or withdraw a Decision, add
    an option; drop, reopen or convert a Question, with the Decision it
    becomes; amend, retire or withdraw a Ruling's text; retract a Finding or
    clear its mark; retire or reopen a Risk; add or remove a link, both ends;
    add a source, refresh or remove one, its record): the record's id whole,
    or its text (a Decision's question, a Question's text, a Finding's or a
    Risk's statement, a Ruling's text in force or pending)
    retiring an agreement or a term: its id, or its text (the definition)
    approving or rejecting a Ruling's create or amend text, approving an
    agreement, agreeing to a term: that text, as above
    approving or rejecting a Ruling's retire text: the Ruling's id, or its
    text in force (a merge's retire texts are all alike)
    creating a record (a Decision, a Question, a Risk, a Ruling, an
    agreement, a term): its question, text or statement (a term's name,
    definition and aliases)
    closing a round: nothing; it closes the topic's open round

An id is named whole: not inside a longer id, and not followed by '.' and a
digit. A text binds only from MIN_BINDING_TEXT characters on (spaces
normalised); a shorter one binds nothing and the dialog names the id. The
options a choice lists are stored as given: an option is a label or a dict of
`label`, `description` and `act`, and any other key is refused. An act on
a text the user approves names the text the user saw (a Ruling text's
`text_id`, a term's `expected_version`, an agreement's `expected_text`); a
mismatch with the current one is a `CONFLICT`.

Every change of a record writes one `record_events` row. Ids are allocated
from one counter per prefix in `meta` (`seq:RUL` and so on), inside the
write transaction, four digits zero-padded, never reused.

Sources are read only: a file target is opened for reading to take its title
and sha256, and only when it is a regular file; nothing is written to a
vault, and Zotero is never contacted (its title and citation come from the
caller).

The writes to the old tables (glossary terms, rounds, `annotation_events`)
do not refresh the project's `_expnote` export; a CLI command that calls this
module through `discuss_cli._write` refreshes it after the commit.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import os
import re
import secrets
import sqlite3
import unicodedata
from collections.abc import Callable
from pathlib import Path

from expnote.db import now_iso
from expnote.path_guard import (
    NotRegularFileError,
    UnreadableFileError,
    open_regular_nofollow,
)
from expnote.research import agent_products, doc_ids
from expnote.research import annotation_outcomes as _outcomes
from expnote.research.annotation_store import (
    ANNOTATION_INTENTS,
    CATEGORY_ACTIONS,
    DEFAULT_ANNOTATION_CATEGORY,
    RECALLABLE_ASK_SQL,
    REQUEST_ACTION,
    RESERVED_ACTION_ROWS,
    check_annotation_category,
    check_annotation_intent,
)
from expnote.research.errors import ResearchError
from expnote.research.glossary import term_key
from expnote.research.methodology_names import AGREEMENT_PREFIX, BY_KIND

# An agent's name: `agent:` and ASCII letters, digits, '.', '_' and '-', with
# at least one letter or digit.
AGENT_RE = re.compile(r"agent:(?=[._-]*[A-Za-z0-9])[A-Za-z0-9._-]+")
RELS = (
    "supports",
    "contradicts",
    "tests",
    "produced",
    "supersedes",
    "depends-on",
    "raised-in",
)
RULING_SETS = ("subject", "constraints", "main-line", "evaluation")
GRADES = ("real-training", "toy", "derivation", "literature")
SOURCE_KINDS = (
    "plan-material",
    "document",
    "markdown",
    "zotero",
    "obsidian",
    "file",
    "uri",
)
PLAN_PARTS = ("plan", "evidence", "result", "analysis")
# The Overview document kinds (NULL topic); discussions.DISCUSSION_DOC_KINDS
# and discussions.OVERVIEW_DOC_KINDS are the canonical constants.
OVERVIEW_DOC_KINDS = PLAN_PARTS
SOURCE_OWNERS = ("finding", "decision", "question", "risk")
ZOTERO_KEY = re.compile(r"[A-Z0-9]{8}")
ZOTERO_LIBRARY = re.compile(r"(group:\d+)?")
# Tables of the objects that are not records, by id prefix (3.15 step 2).
UNRECORDED = (
    ("BR-", "brief", "discussion_briefs", "id"),
    ("BAT-", "batch", "review_batches", "batch_id"),
    ("TERM-", "term", "glossary_terms", "id"),
    (AGREEMENT_PREFIX, "agreement", "working_agreements", "wa_id"),
)


# ---- errors -------------------------------------------------------------------------


def _usage(message, remediation=None, code="USAGE_BAD_OPTION"):
    return ResearchError(code, message, exit_code=2, remediation=remediation)


def _conflict(message, remediation=None, code="CONFLICT"):
    return ResearchError(code, message, exit_code=5, remediation=remediation)


def _not_found(message):
    return ResearchError("ADDRESS_NOT_FOUND", message, exit_code=3)


def _is_overview_annotation(store, ident):
    """True for an annotation on an Overview or Runs document (no topic).

    Those annotations are published on save and never take part in a
    methodology flow (R7): no record links to one, no Ruling or Decision is
    raised from one, and an agent never settles one."""
    row = store.conn.execute(
        "SELECT a.topic_id, d.doc_kind FROM annotations a "
        "LEFT JOIN discussion_docs d ON d.doc_id=a.doc_id WHERE a.id=?",
        (ident,),
    ).fetchone()
    if row is None:
        return False
    return (
        row[0] is None
        or row[1] in OVERVIEW_DOC_KINDS
        or row[1] == "runs_doc"
    )


def _refuse_overview_annotation(store, ident, what):
    if isinstance(ident, str) and _is_overview_annotation(store, ident):
        raise _conflict(
            f"{ident} is an Overview document annotation; {what} is refused "
            "(Overview annotations never join a methodology flow)",
            "answer it on its document (`expnote methodology reply`, status "
            "answered or open); raise the question in a discussion topic",
            code="OVERVIEW_ANNOTATION_ISOLATED",
        )


def _words_required(message, remediation=None):
    return ResearchError(
        "USER_WORDS_REQUIRED",
        message,
        exit_code=7,
        remediation=remediation
        or "relay the user's own sentence (quote) or terminal choice (choice)",
    )


def _choice_mismatch(message, remediation=None, code="CHOICE_MISMATCH"):
    return ResearchError(
        code,
        message,
        exit_code=7,
        remediation=remediation
        or "relay the dialog as the user saw it and the option the user "
        "picked; ask again if it does not name this act",
    )


def _whole_number(value, what):
    if not isinstance(value, int) or isinstance(value, bool):
        raise _usage(f"{what} (an integer) is required", "show the user the text again")
    return value


def _norm_label(text):
    return " ".join(str(text).split()).casefold()


# ---- the user's words ----------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Words:
    """What the user said or did, as it will be stored in `user_words`.

    Build it with `quoted`, `chosen` or `clicked`. `relayed_by` is the agent
    that transcribed it ("agent:<model>", not a reserved name) or "web" for
    the page. `description` is the dialog's own text beside its question.
    """

    kind: str
    relayed_by: str
    quote: str | None = None
    question: str | None = None
    selected: tuple = ()
    shown: tuple | None = None
    said_at: str | None = None
    topic: str | None = None
    description: str | None = None
    # Per selected item of a choice that lists `shown`: whether the item named
    # its shown option by the option's label (with or without the option's
    # description after a separator) and not by the description text alone.
    by_label: tuple = dataclasses.field(
        default=(), init=False, repr=False, compare=False
    )

    def __post_init__(self):
        self._check_types()
        if self.kind not in ("quote", "choice", "page"):
            raise _usage("the user's words are a quote, a choice or a page click")
        if self.relayed_by != "web" and not is_agent(self.relayed_by):
            raise _usage(
                "relayed_by is 'web' or 'agent:<model>' (not a reserved name)",
                code="USAGE_BAD_ACTOR",
            )
        if self.kind == "page" and self.relayed_by != "web":
            raise _usage("a page click is relayed by 'web'")
        if self.kind == "quote" and not _filled(self.quote):
            raise _words_required("the user's quote is empty")
        if self.kind == "choice" and not (_filled(self.question) and self.selected):
            raise _words_required(
                "a choice needs the dialog's question and a selection"
            )
        if self.kind == "page" and not self.selected:
            raise _usage("a page click names its button")
        if self.kind == "page" and self.shown is not None:
            # Each button pressed, and the option it acted on, was shown.
            labels = {item["label"] for item in self.shown}
            missing = [item for item in self.selected if item not in labels]
            if missing:
                raise _usage(
                    f"a page click selects {missing}, which the page did not show",
                    "list every button and option the card showed",
                )
        if self.kind == "choice" and self.shown is not None:
            # A selected label, act and description are kept as the dialog
            # showed them on the option selected, not in the selection's own
            # case and spacing (`shown_option` checked that the option was
            # shown with each of them).
            selected, by_label = [], []
            for item in self.selected:
                option, named = self._resolve(item)
                selected.append({key: option[key] for key in item})
                by_label.append(named)
            object.__setattr__(self, "selected", tuple(selected))
            object.__setattr__(self, "by_label", tuple(by_label))

    def _check_types(self):
        """USAGE_BAD_OPTION for a field of the wrong type: strings, `selected`
        a tuple (of button names for a page click, else of options), `shown`
        None or a tuple of options; an option is a dict of OPTION_KEYS with
        string values and a label."""
        hint = "build the user's words with quoted, chosen or clicked"
        for name in ("kind", "relayed_by"):
            if not isinstance(getattr(self, name), str):
                raise _usage(f"Words.{name} is a string", hint)
        for name in ("quote", "question", "said_at", "topic", "description"):
            if getattr(self, name) is not None and not isinstance(
                getattr(self, name), str
            ):
                raise _usage(f"Words.{name} is a string or None", hint)
        if not isinstance(self.selected, tuple):
            raise _usage("Words.selected is a tuple", hint)
        if self.shown is not None and not isinstance(self.shown, tuple):
            raise _usage("Words.shown is a tuple or None", hint)
        if self.kind == "page":
            if not all(isinstance(item, str) for item in self.selected):
                raise _usage("a page click's selected items are button names", hint)
            items = self.shown or ()
        else:
            items = self.selected + (self.shown or ())
        for item in items:
            if not (
                isinstance(item, dict)
                and _filled(item.get("label"))
                and set(item) <= _option_keys(item, self.kind == "page")
                and all(isinstance(value, str) for value in item.values())
            ):
                raise _usage(
                    "an option of the user's words is a dict of label, "
                    "description and act, each a string",
                    hint,
                )

    @property
    def actor(self):
        return "web" if self.relayed_by == "web" else "user"

    def shown_option(self, item):
        """The one shown option a selected item names (`_resolve`)."""
        return self._resolve(item)[0]

    def _resolve(self, item):
        """(the one shown option a selected item names, whether it names it by
        the option's label): `_names`, its text being the shown description;
        CHOICE_MISMATCH when none or several do, or when the item carries a
        description or an act that option was not shown with: what is stored
        as selected was shown."""
        hits = [
            option
            for option in self.shown
            if _names(item["label"], option["label"], option.get("description"))
        ]
        if len(hits) != 1:
            raise _choice_mismatch(
                f"the choice selects {item['label']!r}, which "
                + (
                    "names more than one option the dialog showed"
                    if hits
                    else "the dialog did not show"
                )
            )
        option = hits[0]
        if "act" in item and _norm_label(item["act"]) != _norm_label(
            option.get("act", "")
        ):
            raise _choice_mismatch(
                f"the choice selects {item['label']!r} as the act {item['act']!r}, "
                f"but the dialog showed it as {option.get('act')!r}"
            )
        if "description" in item and (
            "description" not in option
            or _one_line(item["description"]) != _one_line(option["description"])
        ):
            raise _choice_mismatch(
                f"the choice selects {item['label']!r} with a description the "
                "dialog did not show with that option",
            )
        return option, _names_by_label(
            item["label"], option["label"], option.get("description")
        )

    def texts_shown(self):
        """The dialog's question, its description and the label and
        description of each option it showed (of the selected ones when it
        lists none); a choice only."""
        items = self.selected if self.shown is None else self.shown
        return [self.question or "", self.description or ""] + [
            str(item.get(key) or "")
            for item in items
            if isinstance(item, dict)
            for key in ("label", "description")
        ]


def _filled(value):
    return isinstance(value, str) and bool(value.strip())


OPTION_KEYS = frozenset({"label", "description", "act"})
# A page click may store a field the user typed as a shown item
# {label: <field>, act: "typed", text: <what was typed>}.
TYPED_KEYS = OPTION_KEYS | {"text"}


def _option_keys(item, typed):
    """The keys an option `item` may carry: OPTION_KEYS, and `text` on a
    page item with act `typed` (`typed` true for a page click)."""
    return TYPED_KEYS if typed and item.get("act") == "typed" else OPTION_KEYS


def _options(value, what, typed=False):
    """A dialog's options as a tuple of {label, description?, act?} dicts,
    each value as given; an option with another key is refused, since the
    words store the options as shown. With `typed` (a page click) an item
    with act `typed` also carries `text`, what the user typed. A value of
    another type (a number, a boolean) is a usage error."""
    if value is None:
        items = []
    elif isinstance(value, (str, dict)):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise _usage(
            f"the {what} options are a label, an option or a list of them, "
            f"not {type(value).__name__}",
            "copy each option as the dialog showed it: its label, its "
            "description and the act it stands for",
        )
    out = []
    for item in items:
        if isinstance(item, str) and item.strip():
            out.append({"label": item})
        elif isinstance(item, dict) and _filled(item.get("label")):
            keys = _option_keys(item, typed)
            if set(item) - keys:
                raise _usage(
                    f"a {what} option has the keys label, description and act; "
                    f"not {sorted(map(str, set(item) - keys))}",
                    "copy each option as the dialog showed it: its label, its "
                    "description and the act it stands for",
                )
            if item.get("act") is not None and not _filled(item["act"]):
                raise _usage(f"a {what} option's act is a non-empty string")
            out.append(
                {
                    k: item[k]
                    for k in ("label", "description", "act", "text")
                    if item.get(k) is not None
                }
            )
        else:
            raise _usage(
                f"each {what} option is a label or {{label, description, act}}"
            )
    return tuple(out)


def quoted(text, *, relayed_by, said_at=None, topic=None):
    """The user's own sentence, verbatim (typed on the page: relayed_by='web')."""
    return Words("quote", relayed_by, quote=text, said_at=said_at, topic=topic)


def chosen(
    question,
    selected,
    *,
    relayed_by,
    description=None,
    shown=None,
    said_at=None,
    topic=None,
):
    """A terminal dialog: the question shown and the option(s) the user picked.

    `selected` and `shown`: a label, or {label, description?, act?}, or a list
    of them. `shown` is every option the dialog offered; for a user act each
    carries `act`, the act that option stands for (`approve`, `reject`, an
    option's label ...; see the module docstring), and the selected options
    must stand for the act performed. A selected option names one shown
    option and carries no description or act that option was not shown
    with. `description`: the dialog's own text beside its question, stored
    as given.
    """
    return Words(
        "choice",
        relayed_by,
        question=question,
        selected=_options(selected, "selected"),
        shown=None if shown is None else _options(shown, "shown"),
        said_at=said_at,
        topic=topic,
        description=description,
    )


CHOICE_KEYS = frozenset({"question", "selected", "description", "shown", "said_at"})


def relayed_words(*, quote=None, choice=None, relayed_by, topic=None):
    """The user's words as an agent relays them: exactly one of `quote` (the
    user's sentence, stored verbatim) or `choice` (the terminal dialog as a
    dict {question, selected, description?, shown?, said_at?}, as `chosen`
    takes it). Neither is USER_WORDS_REQUIRED; both, or a choice with a
    field of the wrong type, a usage error; a selection the dialog did not
    show, CHOICE_MISMATCH. Nothing here checks the choice against an act or
    the record acted on: the act does."""
    if quote is None and choice is None:
        raise _words_required("the user's words are required")
    if quote is not None and choice is not None:
        raise _usage(
            "the user's words are a quote or a choice, not both",
            "relay the sentence the user typed as the quote, or the dialog the "
            "user answered as the choice",
        )
    if quote is not None:
        if not isinstance(quote, str):
            raise _usage("the quote is the user's sentence, a string")
        return quoted(quote, relayed_by=relayed_by, topic=topic)
    if not isinstance(choice, dict) or set(choice) - CHOICE_KEYS:
        extra = sorted(set(choice) - CHOICE_KEYS) if isinstance(choice, dict) else []
        raise _usage(
            "a choice is {question, selected, description?, shown?, said_at?}"
            + (f"; unknown keys {extra}" if extra else ""),
            "copy the dialog: its question, every option shown with its act, and "
            "the label the user picked",
        )
    for key in ("question", "description", "said_at"):
        if choice.get(key) is not None and not isinstance(choice[key], str):
            raise _usage(f"the choice's {key} is a string")
    return chosen(
        choice.get("question"),
        choice.get("selected"),
        relayed_by=relayed_by,
        description=choice.get("description"),
        shown=choice.get("shown"),
        said_at=choice.get("said_at"),
        topic=topic,
    )


def clicked(button, *, quote=None, topic=None):
    """A button the user pressed on the page, with any sentence typed beside it."""
    return Words(
        "page",
        "web",
        quote=quote.strip() if _filled(quote) else None,
        selected=(button,) if _filled(button) else (),
        topic=topic,
    )


def page_words(buttons, *, shown, description=None, quote=None, topic=None):
    """A page click with what the page showed: `buttons`, the names of the
    buttons pressed (in order), each the label of an item of `shown`;
    `shown`, the card's buttons and the records it
    named, each {label, description?, act?}, and the fields the user typed,
    each {label: <field>, act: "typed", text}; `description`, the card's text as
    the page showed it. `quote` is the sentence the user typed on the page,
    kept as typed (None when nothing was typed)."""
    return Words(
        "page",
        "web",
        quote=quote if _filled(quote) else None,
        selected=tuple(buttons),
        shown=_options(shown, "shown", typed=True),
        description=description,
        topic=topic,
    )


# Names that stand for the user, the page or expnote itself; an agent never
# acts or relays under them, with or without the `agent:` prefix.
RESERVED_NAMES = ("user", "web", "system")


_ZERO_WIDTH = dict.fromkeys((0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD))


# Stripped from both ends of a name before it is compared with the reserved
# names: `agent:user.` and `agent:-web_` are the reserved names.
_NAME_EDGES = " \t._-"


def reserved_agent(name):
    """Whether `name` is a reserved name: user, web or system, in any case,
    bare or behind one or more `agent:` prefixes, compared after NFKC
    normalisation with zero-width characters removed and leading and
    trailing '.', '_', '-' stripped (a full-width, zero-width or punctuated
    look-alike is the reserved name)."""
    core = name if isinstance(name, str) else ""
    core = unicodedata.normalize("NFKC", core).translate(_ZERO_WIDTH).strip()
    core = core.strip(_NAME_EDGES)
    while core.casefold().startswith("agent:"):
        core = core[len("agent:") :].strip(_NAME_EDGES)
    return core.casefold() in RESERVED_NAMES


def is_agent(name):
    """Whether `name` is an agent's name: 'agent:<model>' and not reserved."""
    return (
        isinstance(name, str)
        and AGENT_RE.fullmatch(name) is not None
        and not reserved_agent(name)
    )


def _actor(by):
    """(event actor, Words or None) for `by`."""
    if isinstance(by, Words):
        return by.actor, by
    if is_agent(by):
        return by, None
    raise _usage(
        "by is 'agent:<model>' (user, web and system are reserved) or the "
        "user's words (quoted, chosen, clicked)",
        code="USAGE_BAD_ACTOR",
    )


def _user_only(by, what):
    if not isinstance(by, Words):
        raise _words_required(f"only the user {what}")
    return _actor(by)


def _agent_only(by, what):
    actor, words = _actor(by)
    if words is not None:
        raise _usage(f"{what} is an agent's act", code="USAGE_AGENT_ACT")
    return actor


_LABEL_SEPARATORS = (":", ")", ".", "-")


def _names_by_label(selected_label, label, text=None):
    """Whether a selected label names an option by its label: with case and
    spaces normalised it equals the option's label, or the label, one of
    ':', ')', '.', '-' and the text."""
    picked, label = _norm_label(selected_label), _norm_label(label)
    if picked == label:
        return True
    if not isinstance(text, str) or not text.strip():
        return False
    text = _norm_label(text)
    rest = picked[len(label) :].lstrip() if picked.startswith(label) else ""
    return rest[:1] in _LABEL_SEPARATORS and rest[1:].strip() == text


def _names(selected_label, label, text=None):
    """Whether a selected label names an option: by its label
    (`_names_by_label`) or by its text alone. A prefix alone never matches."""
    if _names_by_label(selected_label, label, text):
        return True
    return (
        isinstance(text, str)
        and bool(text.strip())
        and _norm_label(selected_label) == _norm_label(text)
    )


def _picks(selected_label, option):
    """Whether a selected label names a Decision's option (`_names`)."""
    return _names(selected_label, option["label"], option["text"])


def _check_choice_option(store, rec_id, words, label):
    """A choice that answers a Decision selects that option and no other. A
    selected item names an option by its label as the dialog showed it
    (`_picks`). When it named its shown option by that option's label
    (`Words.by_label`), the act the dialog showed the option with names the
    Decision's option whose label it equals exactly, and no option by its
    text; so a dialog may label its options otherwise than the Decision does.
    An item that named its shown option by the description text alone is
    judged by the shown label alone, its act ignored. The label and the act
    must name the same option."""
    if words.kind != "choice":
        return
    options = [
        dict(r)
        for r in store.conn.execute(
            "SELECT label, text FROM decision_options WHERE rec_id=?", (rec_id,)
        )
    ]
    named = {
        option["label"]
        for option in options
        for item in words.selected
        if _picks(item["label"], option)
    }
    if words.shown is not None:
        acts = {
            _norm_label(act)
            for item, by_label in zip(words.selected, words.by_label, strict=True)
            if by_label and (act := words.shown_option(item).get("act")) is not None
        }
        named |= {
            option["label"]
            for option in options
            if _norm_label(option["label"]) in acts
        }
    if named != {label}:
        raise _choice_mismatch(
            f"the choice selects {[i['label'] for i in words.selected]}, which does "
            f"not name option {label!r} of {rec_id} alone"
        )


def _check_choice_text(words, body):
    """A choice that acts on a text showed that text whole (spaces normalised)
    in its question, an option's description or an option's label."""
    if words.kind != "choice":
        return
    text = _one_line(body)
    if not any(text in _one_line(shown) for shown in words.texts_shown()):
        raise _choice_mismatch(
            "the dialog's question and options do not contain the text acted on "
            "verbatim",
            code="CHOICE_TEXT_MISMATCH",
        )


# The characters that may not touch an id on either side for it to be
# named whole; only ASCII ones, so text in other scripts may sit directly
# next to an id (`DSN-0001` between two Greek letters, `\u03b1DSN-0001\u03b2`,
# names DSN-0001).
_ID_EDGE = "A-Za-z0-9_-"


def _whole_id(pattern):
    """A regex matching `pattern` (an id, or a family of ids) whole."""
    return re.compile(rf"(?<![{_ID_EDGE}]){pattern}(?![{_ID_EDGE}]|\.[0-9])")


def _names_id(texts, ident):
    """Whether one of `texts` contains the id `ident` whole: not directly
    after an ASCII letter, digit, '_' or '-', and not directly before one of
    these or before '.' and an ASCII digit (`RUL-0001.5` does not name
    `RUL-0001`)."""
    named = _whole_id(re.escape(ident))
    return any(named.search(text) for text in texts)


def _names_other_id(texts, ident):
    """Whether one of `texts` names, whole, an id with the prefix of the
    record id `ident` (the same kind of record) other than `ident`."""
    match = re.fullmatch(r"([A-Z]+-)[0-9]+", ident)
    if match is None:
        return False
    family = _whole_id(rf"{re.escape(match.group(1))}[0-9]+")
    return any(
        found.group(0) != ident for text in texts for found in family.finditer(text)
    )


# A record's text binds a choice to it only from this length on (spaces
# normalised); a shorter one ("Q?") is contained in too many dialogs.
MIN_BINDING_TEXT = 12


def _binds(text):
    """Whether `text` is long enough to name its record in a dialog."""
    return _filled(text) and len(_one_line(text)) >= MIN_BINDING_TEXT


def _check_choice_names(words, ids):
    """A choice shows each of `ids` (record ids) in its question, its
    description, an option's description or an option's label, as a whole
    id: not inside a longer one (CHOICE_TEXT_MISMATCH)."""
    if not isinstance(words, Words) or words.kind != "choice":
        return
    shown = words.texts_shown()
    for ident in ids:
        if not _names_id(shown, ident):
            raise _choice_mismatch(
                f"the dialog does not name {ident}, which this approval retires",
                code="CHOICE_TEXT_MISMATCH",
            )


def _check_target(words, ident, *texts):
    """A choice names the record or object `ident` it acts on: the dialog
    (question, description, an option's label or description) contains
    `ident` as a whole id (`_names_id`), or one of `texts` (its question,
    statement or text) whole with spaces normalised, a text of at least
    MIN_BINDING_TEXT characters (CHOICE_TEXT_MISMATCH otherwise). A dialog
    that names another id of the same kind (same prefix) and not `ident` is
    about that record: no text binds it to `ident`. A quote, a page click or
    no words pass unchecked."""
    if not isinstance(words, Words) or words.kind != "choice":
        return
    shown = words.texts_shown()
    if _names_id(shown, ident):
        return
    if _names_other_id(shown, ident):
        raise _choice_mismatch(
            f"the dialog names another record of the kind of {ident} and not "
            f"{ident}, so its text does not say the user acted on {ident}",
            code="CHOICE_TEXT_MISMATCH",
        )
    lines = [_one_line(text) for text in shown]
    for text in texts:
        if _binds(text) and any(_one_line(text) in line for line in lines):
            return
    raise _choice_mismatch(
        f"the dialog names neither {ident} nor its text, so it does not say "
        "which record the user acted on",
        code="CHOICE_TEXT_MISMATCH",
    )


def _naming_texts(words):
    """The texts of the user's words that may name a record: a choice's
    dialog (`texts_shown`), a quote's sentence, or what a page click showed
    (the card's text and the label and description of each button and
    record it listed)."""
    if words.kind == "choice":
        return words.texts_shown()
    if words.kind == "page":
        return [words.description or ""] + [
            str(item.get(key) or "")
            for item in words.shown or ()
            for key in ("label", "description")
        ]
    return [words.quote or ""]


def _check_link_words(store, words, src, rel, dst):
    """The user's words that add or remove the link `src rel dst` name it.
    A choice names both ends (`_check_record`). A quote or a page click
    names an end as a whole id: the record a `supersedes` link takes out of
    force or puts back (`dst`; spec 16 items 65, 73), else `src` or `dst`
    (CHOICE_TEXT_MISMATCH otherwise). No words (an agent) pass unchecked."""
    if not isinstance(words, Words):
        return
    if words.kind == "choice":
        _check_record(store, words, src)
        _check_record(store, words, dst)
        return
    texts = _naming_texts(words)
    ends = (dst,) if rel == "supersedes" else (src, dst)
    if not any(_names_id(texts, end) for end in ends):
        named = " or ".join(ends)
        raise _choice_mismatch(
            f"the user's words do not name {named} as a whole id, so they do "
            f"not say the user acted on {src} {rel} {dst}",
            f"relay words of the user that name {named}, or ask the user again",
            code="CHOICE_TEXT_MISMATCH",
        )


def _record_texts(store, rec_id):
    """The texts that name a record in a dialog, by kind: a Decision's
    question, a Question's text, a Finding's or Risk's statement, a Ruling's
    text in force and its pending text; none for other kinds (their id)."""
    kind = _kind(store, rec_id)
    if kind == "decision":
        return [_decision(store, rec_id)["question"]]
    if kind == "question":
        return [question_row(store, rec_id)["text"]]
    if kind == "finding":
        return [finding_row(store, rec_id)["statement"]]
    if kind == "risk":
        return [risk_row(store, rec_id)["statement"]]
    if kind == "ruling":
        view = ruling(store, rec_id)
        return [t["body"] for t in (view["text"], view["pending"]) if t]
    return []


def _check_record(store, words, rec_id):
    """`_check_target` for a record, with the texts that name it."""
    if isinstance(words, Words) and words.kind == "choice":
        _check_target(words, rec_id, *_record_texts(store, rec_id))


def _check_text_binds(words, ident, body):
    """A choice acting on the text `body` of `ident` (a Ruling's create or
    amend text, an agreement's text, a term's definition), which the dialog
    showed (`_check_act`), is bound to `ident` by that text (`_check_target`):
    a text shorter than MIN_BINDING_TEXT, or a dialog naming another record
    of the same kind, binds nothing, and the dialog names `ident`."""
    _check_target(words, ident, body)


def _check_act(words, act, *texts):
    """The user's words authorize `act`. A terminal choice lists the options
    it showed, and each option it selects declares `act` (CHOICE_MISMATCH);
    each of `texts` appears whole in the dialog (CHOICE_TEXT_MISMATCH). A
    quote, a page click or no words (an agent) pass unchecked."""
    if not isinstance(words, Words) or words.kind != "choice":
        return
    if words.shown is None:
        raise _choice_mismatch(
            f"the choice does not list the options the dialog showed with their "
            f"acts, so it does not authorize {act!r}"
        )
    for item in words.selected:
        declared = words.shown_option(item).get("act")
        if declared is None:
            raise _choice_mismatch(
                f"the selected option {item['label']!r} declares no act, so it does "
                f"not authorize {act!r}"
            )
        if _norm_label(declared) != _norm_label(act):
            raise _choice_mismatch(
                f"the selected option {item['label']!r} stands for {declared!r}, "
                f"not {act!r}"
            )
    for text in texts:
        _check_choice_text(words, text)


def _shown_json(words):
    """`user_words.shown_json`: the options shown as a list; with the dialog's
    description, {"description": ..., "options": [...]} (the table has no
    column of its own for it)."""
    if words.shown is None and words.description is None:
        return None
    options = None if words.shown is None else list(words.shown)
    if words.description is None:
        return _json(options)
    return _json({"description": words.description, "options": options})


def shown_of(row):
    """(description, options) of a `user_words` row: the dialog's
    description (None without one) and the options it showed (None when
    not listed)."""
    raw = row["shown_json"]
    value = json.loads(raw) if raw else None
    if isinstance(value, dict):
        return value.get("description"), value.get("options")
    return None, value


def record_words(store, words):
    """Store the user's words; returns `words_id`."""
    if not isinstance(words, Words):
        raise _words_required("the user's words are required")
    if words.kind == "choice" and words.shown is None:
        raise _choice_mismatch(
            "the choice does not list the options the dialog showed, so what "
            "it selects cannot be checked against them"
        )
    if words.topic is not None:
        _topic_row(store, words.topic)
    with write(store):
        cur = store.conn.execute(
            "INSERT INTO user_words(kind, quote, question, shown_json, selected_json, "
            "said_at, relayed_by, topic_id, recorded_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                words.kind,
                words.quote,
                words.question,
                _shown_json(words),
                _json(list(words.selected)) if words.selected else None,
                words.said_at,
                words.relayed_by,
                words.topic,
                now_iso(),
            ),
        )
        return cur.lastrowid


# ---- plumbing -----------------------------------------------------------------------


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


@contextlib.contextmanager
def write(store):
    """A transaction, or a savepoint inside the caller's transaction; a
    constraint the schema refuses becomes `CONSTRAINT_VIOLATED`."""
    conn = store.conn
    try:
        if conn.in_transaction:
            name = f"m{secrets.token_hex(4)}"
            conn.execute(f"SAVEPOINT {name}")
            try:
                yield
            except BaseException:
                conn.execute(f"ROLLBACK TO {name}")
                conn.execute(f"RELEASE {name}")
                raise
            conn.execute(f"RELEASE {name}")
        else:
            with store.transaction():
                yield
    except sqlite3.IntegrityError as error:
        raise ResearchError(
            "CONSTRAINT_VIOLATED", f"the store refused the write: {error}", exit_code=5
        ) from None


def _event(store, rec_id, action, actor, *, words_id=None, before=None, after=None):
    store.conn.execute(
        "INSERT INTO record_events(rec_id, action, actor, words_id, before, after, at) "
        "VALUES(?,?,?,?,?,?,?)",
        (
            rec_id,
            action,
            actor,
            words_id,
            None if before is None else _json(before),
            None if after is None else _json(after),
            now_iso(),
        ),
    )


def _words_id(store, words):
    return None if words is None else record_words(store, words)


def _next_id(store, prefix):
    """The next id for `prefix` ('RUL-' -> 'RUL-0001'); the counter is in meta."""
    key = f"seq:{prefix.rstrip('-')}"
    number = int(store.meta_get(key) or 0)
    while True:
        number += 1
        ident = f"{prefix}{number:04d}"
        taken = store.conn.execute(
            "SELECT 1 FROM records WHERE rec_id=?", (ident,)
        ).fetchone() or (
            prefix == AGREEMENT_PREFIX
            and store.conn.execute(
                "SELECT 1 FROM working_agreements WHERE wa_id=?", (ident,)
            ).fetchone()
        )
        if not taken:
            break
    store.meta_set(key, str(number))
    return ident


def _closer(actor):
    """'user' for the user's act (relayed or on the page), else the agent."""
    return "user" if actor in ("user", "web") else actor


def _one_line(text):
    return " ".join(text.split())


def _text(value, what):
    """`value` stripped: a non-empty string (USAGE_EMPTY_TEXT when empty,
    USAGE_BAD_OPTION when not a string)."""
    _string(value, what)
    if not _filled(value):
        raise _usage(f"{what} is empty", code="USAGE_EMPTY_TEXT")
    return value.strip()


def _string(value, what):
    """USAGE_BAD_OPTION unless `value` is None or a string."""
    if value is not None and not isinstance(value, str):
        raise _usage(f"{what} is text, not {type(value).__name__}")
    return value


def _new_record(store, kind, title, actor):
    rec_id = _next_id(store, BY_KIND[kind].prefix)
    store.conn.execute(
        "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
        "VALUES(?,?,?,?,?)",
        (rec_id, kind, _one_line(title), now_iso(), _closer(actor)),
    )
    return rec_id


def _ident(value):
    """`value` as a record id: a string (USAGE_BAD_OPTION for a list, a
    number or another type, which no record id is)."""
    if not isinstance(value, str):
        raise _usage(
            f"a record id is text, not {type(value).__name__}: {value!r}",
            "give one id (a list of ids goes where the call takes several)",
        )
    return value


def _require_published_record(store, rec_id, kind):
    # The registry preserves an Ask's identity after recall, even if its
    # replacement draft is deleted. Only published annotations are linkable.
    if kind == "annotation" and not store.conn.execute(
        "SELECT 1 FROM annotations WHERE id=? AND visibility='published'", (rec_id,)
    ).fetchone():
        raise _not_found(f"no published annotation {rec_id}")


def _kind(store, rec_id):
    _ident(rec_id)
    row = store.conn.execute(
        "SELECT kind FROM records WHERE rec_id=?", (rec_id,)
    ).fetchone()
    if row is None:
        if _plan_page_title(store, rec_id) is not None:
            return "plan"
        raise _not_found(f"no record {rec_id}")
    _require_published_record(store, rec_id, row[0])
    return row[0]


def _plan_page_title(store, rec_id):
    """The title of the plan page stored under `rec_id`, else None. The plan gets
    its record when something first refers to it (`_ensure_plan_record`)."""
    row = store.conn.execute(
        "SELECT title FROM discussion_docs WHERE doc_id=? AND doc_kind='plan'",
        (rec_id,),
    ).fetchone()
    return row and row[0]


def _ensure_plan_record(store, rec_id):
    title = _plan_page_title(store, rec_id)
    if title is not None:
        store.conn.execute(
            "INSERT INTO records(rec_id, kind, title, created_at, created_by) "
            "SELECT ?, 'plan', ?, ?, 'system' "
            "WHERE NOT EXISTS (SELECT 1 FROM records WHERE rec_id=?)",
            (rec_id, title, now_iso(), rec_id),
        )


def _row(store, table, rec_id, kind):
    _ident(rec_id)
    row = store.conn.execute(
        f"SELECT * FROM {table} WHERE rec_id=?", (rec_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no {kind} {rec_id}")
    return dict(row)


def _topic_row(store, topic):
    row = store.conn.execute(
        "SELECT * FROM discussion_topics WHERE topic_id=?", (topic,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no topic {topic}")
    return dict(row)


def _state(row, allowed, what):
    if row["status" if "status" in row else "state"] not in allowed:
        current = row.get("status", row.get("state"))
        raise _conflict(
            f"{row['rec_id']} is {current}; {what} needs {' or '.join(allowed)}"
        )


def _bump(store, table, rec_id, **values):
    sets = ", ".join(f"{k}=?" for k in values)
    store.conn.execute(
        f"UPDATE {table} SET {sets}{', ' if sets else ''}version=version+1 "
        "WHERE rec_id=?",
        (*values.values(), rec_id),
    )
    return dict(
        store.conn.execute(
            f"SELECT * FROM {table} WHERE rec_id=?", (rec_id,)
        ).fetchone()
    )


# ---- links --------------------------------------------------------------------------


def _check_link(store, src, rel, dst):
    if rel not in RELS:
        raise _usage(f"rel is one of {', '.join(RELS)}")
    if src == dst:
        raise _usage("a record does not link to itself", code="LINK_RULE_VIOLATED")
    src_kind, dst_kind = _kind(store, src), _kind(store, dst)
    for end, kind in ((src, src_kind), (dst, dst_kind)):
        if kind == "annotation":
            _refuse_overview_annotation(store, end, f"linking {src} {rel} {dst}")
    if not store.conn.execute(
        "SELECT 1 FROM link_rules WHERE rel=? AND src_kind=? AND dst_kind=?",
        (rel, src_kind, dst_kind),
    ).fetchone():
        allowed = [
            f"{r[0]} -> {r[1]}"
            for r in store.conn.execute(
                "SELECT src_kind, dst_kind FROM link_rules WHERE rel=? "
                "ORDER BY src_kind, dst_kind",
                (rel,),
            )
        ]
        raise ResearchError(
            "LINK_RULE_VIOLATED",
            f"{rel} does not link a {src_kind} to a {dst_kind}",
            exit_code=2,
            details={"allowed": allowed},
        )
    for end in (src, dst):
        _ensure_plan_record(store, end)
    return src_kind, dst_kind


def live_link(store, src, rel, dst):
    """The live link `src rel dst` (a row), or None."""
    return store.conn.execute(
        "SELECT * FROM links WHERE src=? AND rel=? AND dst=? AND removed_at IS NULL",
        (src, rel, dst),
    ).fetchone()


def _retracted(store, rec_id):
    row = store.conn.execute(
        "SELECT status FROM findings WHERE rec_id=?", (rec_id,)
    ).fetchone()
    return row is not None and row[0] == "retracted"


def _link(store, src, rel, dst, actor, note="", words_id=None):
    _check_link(store, src, rel, dst)
    # A retracted Finding links to nothing and nothing new rests on it; only
    # the Finding that replaces it supersedes it.
    for end, side in ((src, "from"), (dst, "to")):
        if _retracted(store, end) and not (side == "to" and rel == "supersedes"):
            raise _conflict(
                f"{end} is retracted; no link is made {side} it",
                "cite a recorded Finding",
                code="FINDING_RETRACTED",
            )
    if live_link(store, src, rel, dst):
        raise _conflict(f"{src} {rel} {dst} is already linked", code="LINK_EXISTS")
    cur = store.conn.execute(
        "INSERT INTO links(src, rel, dst, note, created_by, created_at) "
        "VALUES(?,?,?,?,?,?)",
        (src, rel, dst, note or "", actor, now_iso()),
    )
    _event(
        store,
        src,
        "link-add",
        actor,
        words_id=words_id,
        after={"link": cur.lastrowid, "rel": rel, "dst": dst, "note": note or ""},
    )
    return cur.lastrowid


def _check_supersedes_add(store, src, dst, words):
    """`supersedes` takes a record out of force only by the user's act.

    A Ruling supersedes a Ruling only through `propose_ruling(supersedes=)`,
    whose merge the user approves. A Decision gains a `supersedes` link to a
    Decision while it is open (the link takes effect when it is decided);
    once it is decided or under review, only with the user's words.
    """
    src_kind, dst_kind = _kind(store, src), _kind(store, dst)
    if src_kind == dst_kind == "ruling":
        raise _usage(
            "a Ruling supersedes a Ruling only by merging",
            "propose the merging Ruling with supersedes",
        )
    if src_kind == dst_kind == "decision":
        status = _decision(store, src)["status"]
        if status in ("superseded", "withdrawn"):
            raise _conflict(f"{src} is {status}; it supersedes nothing")
        if status != "open" and words is None:
            raise _words_required(
                f"{src} is {status}; a supersedes link from it takes {dst} out of "
                "force at once, which only the user decides",
                "add the link while the new Decision is open, or relay the user's "
                "words",
            )


def _supersedes_in_effect(store, src, dst):
    """Whether the live link `src supersedes dst` has changed `dst`'s state."""
    src_kind, dst_kind = _kind(store, src), _kind(store, dst)
    if src_kind == dst_kind == "ruling":
        return _row(store, "rulings", src, "ruling")["state"] in ("in-force", "retired")
    if src_kind == dst_kind == "decision":
        # A successor reopened after it was decided may be what took `dst`
        # out of force: its link counts as in effect too.
        held = _holds(store, src) or (
            _decision(store, src)["status"] == "open" and _ever_decided(store, src)
        )
        return (
            held
            and _decision(store, dst)["status"] == "superseded"
            and _backed(store, live_link(store, src, "supersedes", dst))
        )
    if (src_kind, dst_kind) == ("decision", "question"):
        return _row(store, "questions", dst, "question")["status"] == "converted"
    if src_kind == dst_kind == "finding":
        return _row(store, "findings", dst, "finding")["status"] == "retracted"
    return False


def _agent_link_in_effect(store, src, dst):
    """Whether a link `src supersedes dst` between Decisions that an agent
    added without the user's words is in effect for the user's acts on
    `src` (`_pending_supersedes`): `dst` is superseded, and its latest
    supersession was by `src` (`_supersede_by`). In every other case it is
    pending: the user's act that decides `src` takes `dst` out of force, or
    keeps it out once another Decision is gone. Whether an agent may remove
    the link is `_supersedes_in_effect`."""
    if _decision(store, dst)["status"] != "superseded":
        return False
    found = store.conn.execute(
        "SELECT reasons FROM decision_answers WHERE rec_id=? "
        "AND outcome='superseded' ORDER BY answer_id DESC LIMIT 1",
        (dst,),
    ).fetchone()
    return found is not None and found[0] == f"superseded by {src}"


def _ever_decided(store, rec_id):
    return (
        store.conn.execute(
            "SELECT 1 FROM decision_answers WHERE rec_id=? "
            "AND outcome IN ('decided','kept','changed') LIMIT 1",
            (rec_id,),
        ).fetchone()
        is not None
    )


def _holds(store, src):
    """Whether the Decision `src` keeps the Decisions it supersedes out of
    force when one is restored: it is decided, under review or itself
    superseded. An open Decision, reopened after being decided or never
    decided, and a withdrawn one hold nothing; a link added to an open
    Decision takes effect when that Decision is decided. Whom it holds is
    limited by `_backed`."""
    return _decision(store, src)["status"] in ("decided", "review", "superseded")


def _words_texts(row):
    """The texts of a `user_words` row that may name a record: the quote,
    the dialog's question and description, and the label and description
    of each option or button shown."""
    description, options = shown_of(row)
    return [row["quote"] or "", row["question"] or "", description or ""] + [
        str(item.get(key) or "")
        for item in options or ()
        if isinstance(item, dict)
        for key in ("label", "description")
    ]


def _named_when_decided(store, src, dst):
    """Whether the user's words of an answer that decided, kept or changed
    the Decision `src` name the Decision `dst` as a whole id, counting only
    answers recorded after the user's latest answer, keep or change of
    `dst`: words said before the user put `dst` in force do not replace it.
    Answers are ordered by `answer_id` (one table, one sequence), which
    holds where two acts share a timestamp."""
    found = store.conn.execute(
        "SELECT MAX(answer_id) FROM decision_answers WHERE rec_id=? "
        "AND decided_by='user' AND outcome IN ('decided','kept','changed')",
        (dst,),
    ).fetchone()
    after = found[0] if found and found[0] is not None else 0
    for (words_id,) in store.conn.execute(
        "SELECT words_id FROM decision_answers WHERE rec_id=? AND decided_by='user' "
        "AND outcome IN ('decided','kept','changed') AND words_id IS NOT NULL "
        "AND answer_id > ?",
        (src, after),
    ).fetchall():
        if _names_id(_words_texts(words(store, words_id)), dst):
            return True
    return False


def _link_words(store, link_id):
    """Whether the link `link_id` was added on the user's words."""
    return (
        store.conn.execute(
            "SELECT 1 FROM record_events e JOIN links l ON l.src=e.rec_id "
            "WHERE l.link_id=? AND e.action='link-add' AND e.words_id IS NOT NULL "
            "AND json_extract(e.after, '$.link')=l.link_id LIMIT 1",
            (link_id,),
        ).fetchone()
        is not None
    )


def _backed(store, link):
    """Whether the live link `link` (`src supersedes dst`, both Decisions)
    may keep the superseded `dst` out of force by who stands behind it. A
    Decision the user decided is kept superseded only where the user said
    so: the link was added on the user's words, or the user's words that
    decided, kept or changed `src` after the user last decided `dst` name
    `dst` (`_named_when_decided`). A
    successor the user decided without naming `dst`, or one an agent
    decided, does not take the place of the user's Decision. Any successor
    may keep another Decision superseded."""
    if link is None:
        return False
    if _last_decided_by(store, _decision(store, link["dst"])) != "user":
        return True
    return _link_words(store, link["link_id"]) or _named_when_decided(
        store, link["src"], link["dst"]
    )


def _restore(store, rec_id, why):
    """A superseded Decision that no Decision holds any more (`_holds`) is
    decided again on the answer it had when it was superseded: a `kept`
    answer by 'system' and a `restore` event. One that was under review then
    is under review again: the review marks its supersession cleared are
    marked anew (same reason, source, marker and time). Reopening a
    successor alone restores nothing; restoring is triggered by a successor
    withdrawn or a link removed. A successor holds a Decision the user
    decided only when `_backed` (the link carries the user's words, or the
    user's words that decided the successor name it)."""
    row = _decision(store, rec_id)
    if row["status"] != "superseded":
        return
    for link in store.conn.execute(
        "SELECT l.* FROM links l JOIN records r ON r.rec_id=l.src WHERE l.dst=? "
        "AND l.rel='supersedes' AND l.removed_at IS NULL AND r.kind='decision'",
        (rec_id,),
    ).fetchall():
        if _holds(store, link["src"]) and _backed(store, link):
            return
    found = store.conn.execute(
        "SELECT before FROM record_events WHERE rec_id=? AND action='supersede' "
        "ORDER BY seq DESC LIMIT 1",
        (rec_id,),
    ).fetchone()
    if found is None:
        return
    earlier = json.loads(found[0])
    status = "review" if earlier["status"] == "review" else "decided"
    if status == "review":
        superseded = store.conn.execute(
            "SELECT answer_id FROM decision_answers WHERE rec_id=? "
            "AND outcome='superseded' ORDER BY answer_id DESC LIMIT 1",
            (rec_id,),
        ).fetchone()
        store.conn.execute(
            "INSERT INTO review_marks(rec_id, reason, source, marked_by, marked_at) "
            "SELECT rec_id, reason, source, marked_by, marked_at FROM review_marks "
            "WHERE rec_id=? AND cleared_by_answer=? ORDER BY mark_id",
            (rec_id, superseded[0] if superseded else None),
        )
    _answer(store, rec_id, "kept", "system", option_id=earlier["chosen"], reasons=why)
    after = _bump(
        store,
        "method_decisions",
        rec_id,
        status=status,
        chosen=earlier["chosen"],
        decided_by=earlier["decided_by"],
    )
    _event(store, rec_id, "restore", "system", before=row, after={**after, "why": why})


def add_link(store, src, rel, dst, *, by, note=""):
    """A typed link `src rel dst` allowed by `link_rules`; returns `link_id`.

    `supersedes` between Decisions: an agent adds it while `src` is open and
    it takes effect when `src` is decided; added with the user's words to a
    decided `src`, `src` takes the place of `dst` at once (4.2). Between
    Rulings it is made only by `propose_ruling(supersedes=)`.
    """
    actor, words = _actor(by)
    _check_act(words, "link-add")
    with write(store):
        _check_link_words(store, words, src, rel, dst)
        if rel == "supersedes":
            _check_supersedes_add(store, src, dst, words)
        link_id = _link(store, src, rel, dst, actor, note, _words_id(store, words))
        if rel == "supersedes" and _kind(store, src) == "decision":
            row = _row(store, "method_decisions", src, "decision")
            if row["status"] in ("decided", "review"):
                _supersede_by(store, src, row["decided_by"])
        return link_id


def _unlink(store, row, actor, reason, words_id=None):
    store.conn.execute(
        "UPDATE links SET removed_at=?, removed_by=? WHERE link_id=?",
        (now_iso(), actor, row["link_id"]),
    )
    _event(
        store,
        row["src"],
        "link-remove",
        actor,
        words_id=words_id,
        before={"link": row["link_id"], "rel": row["rel"], "dst": row["dst"]},
        after={"reason": reason},
    )


def _drop_supersedes(store, src, reason, kinds=None):
    """Mark removed the live `supersedes` links from `src` (to `kinds` only,
    when given): `src` was rejected or withdrawn and replaces nothing."""
    for row in store.conn.execute(
        "SELECT l.*, r.kind AS dst_kind FROM links l JOIN records r ON r.rec_id=l.dst "
        "WHERE l.src=? AND l.rel='supersedes' AND l.removed_at IS NULL "
        "ORDER BY l.link_id",
        (src,),
    ).fetchall():
        if kinds is None or row["dst_kind"] in kinds:
            _unlink(store, row, "system", reason)


def remove_link(store, src, rel, dst, *, by, reason):
    """Mark the live link removed; links are never deleted.

    A `supersedes` link that has taken effect (the record it supersedes is
    superseded, retired, converted or retracted) is removed only on the
    user's words. Removing one between Decisions decides the superseded
    Decision again on its earlier answer unless another Decision still holds
    it (`_restore`); other states stay as they are. A link of a pending
    Ruling merge goes with the merge: withdraw or reject its text.
    """
    actor, words = _actor(by)
    _check_act(words, "link-remove")
    reason = _text(reason, "the reason for removing a link")
    with write(store):
        row = live_link(store, src, rel, dst)
        if row is None:
            raise _not_found(f"no live link {src} {rel} {dst}")
        _check_link_words(store, words, src, rel, dst)
        in_effect = False
        if rel == "supersedes":
            if _kind(store, src) == _kind(store, dst) == "ruling" and (
                (_pending_text(store, src) or {}).get("action") == "create"
            ):
                raise _conflict(
                    f"{src} supersedes {dst} belongs to a pending merge",
                    f"withdraw or reject the pending text of {src}",
                )
            in_effect = _supersedes_in_effect(store, src, dst)
            if words is None and in_effect:
                raise _words_required(
                    f"{src} supersedes {dst} has taken effect; only the user removes it"
                )
        _unlink(store, row, actor, reason, _words_id(store, words))
        if rel == "supersedes" and in_effect and _kind(store, dst) == "decision":
            _restore(store, dst, f"the link {src} supersedes {dst} was removed")


def _link_all(store, src, rel, dsts, actor):
    for dst in dsts or ():
        _link(store, src, rel, dst, actor)


# ---- source references --------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Material:
    """A plan-side target as read for a snapshot: title, bytes, absolute path."""

    title: str
    body: bytes
    location: str = ""


# (plan_part, target) -> Material, or None when the target does not exist.
PlanMaterialResolver = Callable[[str, str], "Material | None"]


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _unreadable(path, error):
    return ResearchError(
        "SOURCE_UNREADABLE",
        f"the source target {path} cannot be read: {error.strerror or error}",
        exit_code=3,
        remediation="make the file readable, or cite another source",
    )


def _not_a_file(path):
    return ResearchError(
        "SOURCE_NOT_A_FILE",
        f"the source target {path} is not a regular file (a directory, FIFO, "
        "device or symbolic link); it is not read",
        exit_code=2,
        remediation="cite a regular file",
    )


def _one_line_text(value, what):
    """`value` stripped, '' when None; one line of at most 200 characters."""
    _string(value, what)
    text = (value or "").strip()
    if len(text) > 200 or any(c in text for c in "\n\r\0"):
        raise _usage(f"{what} is one line of at most 200 characters")
    return text


def _read(path):
    """The bytes of the regular file at `path`, or None when nothing is there.

    Callers pass a resolved path. Anything else at its last component (a
    directory, FIFO, socket, device or symbolic link) is refused without
    being read (SOURCE_NOT_A_FILE): the file is opened without following a
    symbolic link there (`O_NOFOLLOW`), so one swapped in after the caller
    checked the path is not followed, and the opened descriptor must be a
    regular file. A file that cannot be read is SOURCE_UNREADABLE. Reading
    leaves the file and its mtime alone.
    """
    try:
        return open_regular_nofollow(path)
    except NotRegularFileError:
        raise _not_a_file(path) from None
    except UnreadableFileError as error:
        raise _unreadable(path, error.error) from None


def markdown_title(raw, fallback):
    """The first `# ` heading after any frontmatter, else `fallback`."""
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, x in enumerate(lines[1:], 1) if x.strip() == "---"), 0)
        lines = lines[end + 1 :]
    for line in lines:
        if line.startswith("# ") and line[2:].strip():
            return line[2:].strip()
    return fallback


def kept_location(ref):
    """Where expnote keeps the file a source names since `project detach`, or None:
    the target of a source never changes, its location does."""
    from expnote.workspace import data_home

    location = ref.get("location") or ""
    kept = os.path.realpath(data_home() / "research" / "content")
    inside = os.path.isabs(location) and Path(location).is_relative_to(kept)
    return location if inside else None


def _markdown_path(target):
    path = Path(str(target)).expanduser()
    if not path.is_absolute():
        raise _usage("a markdown source is an absolute path to a .md file")
    path = path.resolve()
    if path.suffix.lower() != ".md":
        raise _usage(f"a markdown source is a .md file: {path}")
    return path


def _obsidian_path(target, vault_root):
    """(the note's normalised vault-relative path, its absolute path).

    The path is resolved (`..`, `.`, repeated slashes and symlinks) and
    stored relative to the resolved vault root, so one note has one target.
    """
    if vault_root is None:
        raise _usage("an Obsidian source needs the vault root")
    rel = Path(str(target).strip())
    if rel.is_absolute() or not rel.parts:
        raise _usage("an Obsidian source is a path relative to the vault")
    if rel.suffix.lower() != ".md":
        rel = rel.with_name(rel.name + ".md")
    root = Path(vault_root).expanduser().resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise _usage(f"{target} is outside the vault {root}")
    return path.relative_to(root).as_posix(), path


def _cited_note(store, target, path, vault_root):
    """The target under which a live Obsidian source of the same vault root
    already cites the file at `path` with another spelling (a
    case-insensitive vault mount, a hard link), compared by
    `os.path.samefile`; else `target`. A source is of the same root when its
    stored location is that root joined with its target."""
    root = Path(vault_root).expanduser().resolve()
    for other, location in store.conn.execute(
        "SELECT DISTINCT target, location FROM source_refs WHERE kind='obsidian' "
        "AND removed_at IS NULL AND target!=? AND location!='' ORDER BY target",
        (target,),
    ).fetchall():
        if Path(location) != root / other:
            continue
        try:
            if os.path.samefile(location, path):
                return other
        except OSError:
            continue
    return target


def _snapshot(store, ref, *, vault_root=None, resolve_plan_material=None):
    """The target as it is now: dict(title, content_sha256, location), or None
    when it does not exist. Zotero targets are never read."""
    kind, target = ref["kind"], ref["target"]
    if kind == "markdown":
        path = _markdown_path(kept_location(ref) or target)
        raw = _read(path)
        if raw is None:
            return None
        return dict(
            title=markdown_title(raw, path.name),
            content_sha256=_sha(raw),
            location=str(path),
        )
    if kind == "obsidian":
        if vault_root is None and ref.get("location"):
            path = Path(ref["location"])
        else:
            _, path = _obsidian_path(target, vault_root)
        raw = _read(path)
        if raw is None:
            return None
        return dict(title=path.stem, content_sha256=_sha(raw), location=str(path))
    if kind == "file":
        from expnote.path_guard import NotRegularFileError, UnreadableFileError
        from expnote.research import external_roots

        try:
            digest = external_roots.hash_file_ref(target)
        except ResearchError as error:
            if error.code in external_roots.UNREACHABLE_CODES:
                return None
            raise
        except NotRegularFileError as error:
            raise _usage(str(error), code="SOURCE_NOT_A_FILE") from None
        except UnreadableFileError as error:
            raise ResearchError(
                "SOURCE_UNREADABLE", str(error), exit_code=6
            ) from None
        if digest is None:
            return None
        return dict(
            title=ref["title"],
            content_sha256=digest,
            location=ref.get("location") or "",
        )
    if kind == "uri":  # never fetched
        return dict(
            title=ref["title"], content_sha256=None, location=ref.get("location") or ""
        )
    if kind == "document":
        row = store.conn.execute(
            "SELECT d.title, v.sha256 FROM discussion_docs d JOIN doc_versions v "
            "ON v.doc_id=d.doc_id WHERE d.doc_id=? AND v.version_seq=?",
            (target, ref["version_seq"]),
        ).fetchone()
        if row is None:
            return None
        from expnote.research.annotation_store import effective_sha

        # The text of the cited version now: an amendment changes it.
        sha = effective_sha(store.conn, target, ref["version_seq"]) or row[1]
        return dict(title=row[0], content_sha256=sha, location="")
    if kind == "plan-material":
        if resolve_plan_material is None:
            raise _usage(
                "a plan-material source needs a resolver over the research index",
                "pass resolve_plan_material=view_plan_material(view)",
            )
        material = resolve_plan_material(ref["plan_part"], target)
        if material is None:
            return None
        return dict(
            title=_text(material.title, "the plan material's title"),
            content_sha256=_sha(material.body),
            location=material.location or "",
        )
    return dict(
        title=ref["title"], content_sha256=None, location=""
    )  # zotero: as given


def unrooted(ref):
    """Whether a legacy markdown ref names a path outside every registered
    external root (advisory: it is still read as before)."""
    from expnote.research import external_roots

    if kept_location(ref):
        return False
    return ref.get("kind") == "markdown" and not external_roots.is_rooted(
        ref.get("location") or ref["target"]
    )


def source_row(store, ref_id):
    """The `source_refs` row `ref_id` as a dict (ADDRESS_NOT_FOUND if none)."""
    row = store.conn.execute(
        "SELECT * FROM source_refs WHERE ref_id=?", (ref_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no source reference {ref_id}")
    return dict(row)


def _add_source(
    store,
    rec_id,
    actor,
    *,
    kind,
    target,
    plan_part=None,
    version_seq=None,
    anchor="",
    title=None,
    citation="",
    library="",
    vault_root=None,
    note="",
    resolve_plan_material=None,
    words_id=None,
    location=None,
    provider=None,
):
    owner = _kind(store, rec_id)
    if owner not in SOURCE_OWNERS:
        raise _usage(
            f"a {owner} does not cite sources; findings, decisions, questions and "
            "risks do",
            code="SOURCE_OWNER",
        )
    if kind not in SOURCE_KINDS:
        raise _usage(f"a source kind is one of {', '.join(SOURCE_KINDS)}")
    if (kind == "plan-material") != (plan_part is not None):
        raise _usage("plan_part is given for plan material and only for it")
    if plan_part is not None and plan_part not in PLAN_PARTS:
        raise _usage(f"plan_part is one of {', '.join(PLAN_PARTS)}")
    if (kind == "document") != (version_seq is not None):
        raise _usage("version_seq is given for a document and only for it")
    external = kind in ("file", "uri")
    if external:
        if citation or library:
            raise _usage("citation and library are given for Zotero items only")
    elif kind != "zotero" and (title is not None or citation or library):
        raise _usage(
            "title, citation and library are given for Zotero items only; "
            "expnote reads other targets itself"
        )
    if (location or provider) and not external:
        raise _usage("location and provider are given for file and uri sources only")
    if provider and kind != "uri":
        raise _usage("a provider is given for a uri source only")
    target = _text(target, "the source target")
    anchor = (anchor or "").strip()
    ref = dict(kind=kind, target=target, plan_part=plan_part, version_seq=version_seq)
    if kind == "zotero":
        if not ZOTERO_KEY.fullmatch(target):
            raise _usage("a Zotero item key is 8 capital letters or digits")
        if not ZOTERO_LIBRARY.fullmatch(library or ""):
            raise _usage("a Zotero library is '' (personal) or 'group:<id>'")
        ref["title"] = _text(title, "the Zotero item's title")
        citation = _text(citation, "the Zotero item's citation")
    elif kind == "file":
        from expnote.research import external_roots

        _, _, rel = external_roots.resolve_file_ref(target)
        ref["target"] = target = f"{target.partition(':')[0]}:{rel}"
        ref["title"] = _one_line_text(title, "the file source's title") or rel.rsplit(
            "/", 1
        )[-1]
        ref["location"] = location = _one_line_text(location, "the location")
    elif kind == "uri":
        from expnote.research import external_roots

        ref["target"] = target = external_roots.validate_uri(target)
        ref["title"] = _text(title, "the uri source's title")
        ref["location"] = location = _one_line_text(location, "the location")
        library = _one_line_text(provider, "the provider")
    elif kind == "markdown":
        ref["target"] = target = str(_markdown_path(target))
    elif kind == "obsidian":
        target, path = _obsidian_path(target, vault_root)
        ref["target"] = target = _cited_note(store, target, path, vault_root)
    snap = _snapshot(
        store, ref, vault_root=vault_root, resolve_plan_material=resolve_plan_material
    )
    if snap is None:
        raise ResearchError(
            "SOURCE_MISSING",
            f"the {kind} source {target}"
            + (f" version {version_seq}" if version_seq is not None else "")
            + " does not exist",
            exit_code=3,
        )
    if store.conn.execute(
        "SELECT 1 FROM source_refs WHERE rec_id=? AND kind=? AND target=? AND "
        "coalesce(version_seq,0)=coalesce(?,0) AND anchor=? AND removed_at IS NULL",
        (rec_id, kind, target, version_seq, anchor),
    ).fetchone():
        raise _conflict(f"{rec_id} already cites this source", code="SOURCE_EXISTS")
    at = now_iso()
    cur = store.conn.execute(
        "INSERT INTO source_refs(rec_id, kind, plan_part, target, version_seq, anchor, "
        "title, citation, library, content_sha256, location, note, check_state, "
        "checked_at, created_by, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            rec_id,
            kind,
            plan_part,
            target,
            version_seq,
            anchor,
            snap["title"],
            citation or "",
            library or "",
            snap["content_sha256"],
            snap["location"],
            note or "",
            "unchecked" if kind in ("zotero", "uri") else "ok",
            None if kind in ("zotero", "uri") else at,
            actor,
            at,
        ),
    )
    row = source_row(store, cur.lastrowid)
    _event(store, rec_id, "source-add", actor, words_id=words_id, after=row)
    return row


def add_source(store, rec_id, *, by, kind, target, **options):
    """Cite a source from a Finding, Decision, Question or Risk.

    options: plan_part, version_seq, anchor, title, citation, library,
    vault_root, note, resolve_plan_material. The snapshot (title, sha256,
    absolute path) is read from the target; a Zotero item's title and
    citation are given by the caller. Returns the `source_refs` row.
    """
    actor, words = _actor(by)
    _check_act(words, "source-add")
    with write(store):
        _check_record(store, words, rec_id)
        return _add_source(
            store,
            rec_id,
            actor,
            kind=kind,
            target=target,
            words_id=_words_id(store, words),
            **options,
        )


def inspect_source(store, ref_id, *, vault_root=None, resolve_plan_material=None):
    """Compare a source with its target; writes nothing.

    Returns dict(state, current): state is ok, changed, missing or unchecked
    (Zotero); `current` is the target's snapshot now, or None.
    """
    ref = source_row(store, ref_id)
    if ref["kind"] in ("zotero", "uri"):
        return dict(state="unchecked", current=None)
    snap = _snapshot(
        store, ref, vault_root=vault_root, resolve_plan_material=resolve_plan_material
    )
    if snap is None:
        return dict(state="missing", current=None)
    same = snap["content_sha256"] == ref["content_sha256"]
    return dict(state="ok" if same else "changed", current=snap)


def check_source(store, ref_id, *, by, vault_root=None, resolve_plan_material=None):
    """Record the comparison in `check_state` and `checked_at`; returns the state.

    A `source-check` event is written only when `check_state` changes. A
    target that is not a regular file is recorded `missing` (no file is
    there to cite) and one that cannot be read `unchecked`; the error is then
    raised as it is (SOURCE_NOT_A_FILE, SOURCE_UNREADABLE). Recording a
    check is an agent's act: the user's words are refused (USAGE_AGENT_ACT).
    """
    actor = _agent_only(by, "recording a source check")
    ref = source_row(store, ref_id)
    if ref["removed_at"]:
        raise _conflict(f"source reference {ref_id} was removed")
    try:
        found = inspect_source(
            store,
            ref_id,
            vault_root=vault_root,
            resolve_plan_material=resolve_plan_material,
        )
    except ResearchError as error:
        state = {"SOURCE_NOT_A_FILE": "missing", "SOURCE_UNREADABLE": "unchecked"}
        if error.code not in state:
            raise
        _record_check(store, ref_id, state[error.code], actor)
        raise
    if found["state"] == "unchecked":
        return "unchecked"
    _record_check(store, ref_id, found["state"], actor)
    return found["state"]


def _record_check(store, ref_id, state, actor):
    with write(store):
        ref = source_row(store, ref_id)
        store.conn.execute(
            "UPDATE source_refs SET check_state=?, checked_at=? WHERE ref_id=?",
            (state, now_iso(), ref_id),
        )
        if ref["check_state"] != state:
            _event(
                store,
                ref["rec_id"],
                "source-check",
                actor,
                before={"ref": ref_id, "state": ref["check_state"]},
                after={"ref": ref_id, "state": state},
            )


def refresh_source(store, ref_id, *, by, vault_root=None, resolve_plan_material=None):
    """Take a new snapshot of the target (it changed and the citation holds)."""
    actor, words = _actor(by)
    _check_act(words, "source-refresh")
    with write(store):
        ref = source_row(store, ref_id)
        if ref["removed_at"]:
            raise _conflict(f"source reference {ref_id} was removed")
        _check_record(store, words, ref["rec_id"])
        if ref["kind"] in ("zotero", "uri"):
            raise _usage(
                f"a {ref['kind']} source is not read; remove and cite it again"
            )
        snap = _snapshot(
            store,
            ref,
            vault_root=vault_root,
            resolve_plan_material=resolve_plan_material,
        )
        if snap is None:
            raise ResearchError(
                "SOURCE_MISSING",
                f"the target of source {ref_id} is missing",
                exit_code=3,
            )
        store.conn.execute(
            "UPDATE source_refs SET title=?, content_sha256=?, location=?, "
            "check_state='ok', checked_at=? WHERE ref_id=?",
            (
                snap["title"],
                snap["content_sha256"],
                snap["location"],
                now_iso(),
                ref_id,
            ),
        )
        new = source_row(store, ref_id)
        _event(
            store,
            ref["rec_id"],
            "source-refresh",
            actor,
            words_id=_words_id(store, words),
            before=ref,
            after=new,
        )
        return new


def remove_source(store, ref_id, *, by, reason):
    """Mark a source removed; a Finding's last source cannot be removed."""
    actor, words = _actor(by)
    _check_act(words, "source-remove")
    reason = _text(reason, "the reason for removing a source")
    with write(store):
        ref = source_row(store, ref_id)
        if ref["removed_at"]:
            raise _conflict(f"source reference {ref_id} was already removed")
        _check_record(store, words, ref["rec_id"])
        live = store.conn.execute(
            "SELECT COUNT(*) FROM source_refs WHERE rec_id=? AND removed_at IS NULL",
            (ref["rec_id"],),
        ).fetchone()[0]
        if _kind(store, ref["rec_id"]) == "finding" and live <= 1:
            raise ResearchError(
                "FINDING_NEEDS_SOURCE",
                f"{ref['rec_id']} keeps at least one source",
                exit_code=2,
                remediation="cite the replacement source first, or retract the finding",
            )
        store.conn.execute(
            "UPDATE source_refs SET removed_at=?, removed_by=? WHERE ref_id=?",
            (now_iso(), actor, ref_id),
        )
        _event(
            store,
            ref["rec_id"],
            "source-remove",
            actor,
            words_id=_words_id(store, words),
            before={"ref": ref_id},
            after={"reason": reason},
        )


def view_plan_material(view):
    """A resolver for plan-material sources over a ProjectView (read only).

    plan: the plan page; evidence, result: the note by id, record id or stem;
    analysis: '<workspace>:<doc id>' in a workspace linked to the project.
    """
    from expnote.research import entities
    from expnote.research.index import linked_workspaces
    from expnote.research.runs import open_workspace

    def resolve(plan_part, target):
        if plan_part == "analysis":
            workspace, _, doc_id = target.partition(":")
            if not (workspace and doc_id) or workspace not in linked_workspaces(
                view.context
            ):
                return None
            try:
                conn = open_workspace(workspace)[0]
            except (OSError, sqlite3.Error):
                return None
            try:
                row = conn.execute(
                    "SELECT title, body FROM docs WHERE id=? AND deleted_at IS NULL",
                    (doc_id,),
                ).fetchone()
            finally:
                conn.close()
            if row is None:
                return None
            return Material(row["title"], (row["body"] or "").encode("utf-8"), "")
        try:
            if plan_part == "plan":
                note = entities.find_plan(view, target)
            else:
                note = entities.find_by_id(view, plan_part, target)
        except ResearchError as error:
            if error.code in ("PLAN_NOT_FOUND", "NOT_FOUND"):
                return None
            raise
        if note.carrier == "sqlite":
            from expnote.research.carriers import note_bytes

            raw = note_bytes(view.project_id, note)
            if raw is None:
                return None
            title = note.get("title")
            if not _filled(title):
                title = markdown_title(raw, note.stem)
            # No file on disk: the location names the note by its stem, the
            # name its page is served under (as a vault file's path does).
            return Material(title, raw, f"{note.stem}.md")
        path = view.abs_path(note)
        raw = _read(os.path.realpath(path))
        if raw is None:
            return None
        title = note.get("title")
        if not _filled(title):
            title = markdown_title(raw, note.stem)
        return Material(title, raw, str(path))

    return resolve


# ---- Rulings (4.1) ------------------------------------------------------------------


def _pending_text(store, rec_id):
    row = store.conn.execute(
        "SELECT * FROM ruling_texts WHERE rec_id=? AND status='proposed'", (rec_id,)
    ).fetchone()
    return dict(row) if row else None


def _proposed_in(store, ident, *, required=False):
    if ident is None:
        if required:
            raise _usage(
                "a ruling is proposed in a topic or a document",
                "name the topic or document (proposed_in)",
                code="USAGE_MISSING_OPTION",
            )
        return None
    _refuse_overview_annotation(store, ident, "proposing a Ruling in it")
    kind = _kind(store, ident)
    if kind == "plan" and _plan_page_title(store, ident) is not None:
        _ensure_plan_record(store, ident)  # the plan's page is a document too
    elif kind not in ("topic", "document"):
        raise _usage("a ruling is proposed in a topic or a document")
    return ident


def _propose_text(store, rec_id, action, body, reason, actor, proposed_in, words_id):
    pending = _pending_text(store, rec_id)
    if pending is not None:
        raise _conflict(
            f"{rec_id} already has a pending text ({pending['action']})",
            "withdraw it first, or wait for the user's answer",
        )
    seq = store.conn.execute(
        "SELECT COALESCE(MAX(seq),0)+1 FROM ruling_texts WHERE rec_id=?", (rec_id,)
    ).fetchone()[0]
    cur = store.conn.execute(
        "INSERT INTO ruling_texts(rec_id, seq, action, body, reason, proposed_by, "
        "proposed_in) VALUES(?,?,?,?,?,?,?)",
        (rec_id, seq, action, body, reason or "", _closer(actor), proposed_in),
    )
    row = dict(
        store.conn.execute(
            "SELECT * FROM ruling_texts WHERE text_id=?", (cur.lastrowid,)
        ).fetchone()
    )
    _event(store, rec_id, f"propose-{action}", actor, words_id=words_id, after=row)
    return row


def propose_ruling(
    store, *, set_key, title, body, proposed_in, by, reason="", supersedes=()
):
    """A new Ruling, `proposed`, with its `create` text pending the user.

    `proposed_in`: the topic or document it is proposed in (required).
    `supersedes`: Rulings (or archive records) it merges; a Ruling merged
    must be in force (CONFLICT otherwise: a proposed one is withdrawn or
    amended instead). Each gets a pending `retire` text ("merged into <id>"),
    recorded as this merge's by a `merge` event on the new Ruling. Approving
    the new Ruling's text approves those retire texts on the same words;
    rejecting or withdrawing it rejects or withdraws them and marks its
    `supersedes` links removed. Retire texts proposed otherwise are left
    alone. A merged Ruling that already has a pending text is refused.
    """
    actor, words = _actor(by)
    if set_key not in RULING_SETS:
        raise _usage(f"a ruling set is one of {', '.join(RULING_SETS)}")
    title = _text(title, "the ruling's title")
    body = _text(body, "the ruling's text")
    _check_act(words, "propose", body)
    with write(store):
        proposed_in = _proposed_in(store, proposed_in, required=True)
        words_id = _words_id(store, words)
        rec_id = _new_record(store, "ruling", title, actor)
        ordinal = store.conn.execute(
            "SELECT COALESCE(MAX(ordinal),0)+1 FROM rulings WHERE set_key=?", (set_key,)
        ).fetchone()[0]
        store.conn.execute(
            "INSERT INTO rulings(rec_id, set_key, ordinal, title) VALUES(?,?,?,?)",
            (rec_id, set_key, ordinal, title),
        )
        _event(
            store,
            rec_id,
            "create",
            actor,
            words_id=words_id,
            after=_row(store, "rulings", rec_id, "ruling"),
        )
        _propose_text(
            store, rec_id, "create", body, reason, actor, proposed_in, words_id
        )
        for old in supersedes or ():
            if _kind(store, old) == "ruling":
                state = _row(store, "rulings", old, "ruling")["state"]
                if state != "in-force":
                    raise _conflict(
                        f"{old} is {state}; a merge supersedes only Rulings in force",
                        f"withdraw or amend the pending text of {old} instead"
                        if state == "proposed"
                        else None,
                    )
            _link(store, rec_id, "supersedes", old, actor)
            if _kind(store, old) == "ruling":
                text = _propose_text(
                    store,
                    old,
                    "retire",
                    f"merged into {rec_id}",
                    reason,
                    actor,
                    proposed_in,
                    words_id,
                )
                _event(
                    store,
                    rec_id,
                    "merge",
                    actor,
                    words_id=words_id,
                    after={"ruling": old, "text": text["text_id"]},
                )
        return rec_id


def _ruling_in_force(store, rec_id):
    row = _row(store, "rulings", rec_id, "ruling")
    if row["state"] != "in-force":
        raise _conflict(f"{rec_id} is {row['state']}; only an in-force ruling changes")
    return row


def amend_ruling(store, rec_id, *, body, reason, by, proposed_in=None):
    """Propose new wording for an in-force Ruling; the old text holds meanwhile."""
    actor, words = _actor(by)
    _check_act(words, "amend")
    body = _text(body, "the amended text")
    with write(store):
        _ruling_in_force(store, rec_id)
        _check_record(store, words, rec_id)
        return _propose_text(
            store,
            rec_id,
            "amend",
            body,
            reason,
            actor,
            _proposed_in(store, proposed_in),
            _words_id(store, words),
        )


def retire_ruling(store, rec_id, *, reason, by, proposed_in=None):
    """Propose retiring an in-force Ruling (the text is the reason)."""
    actor, words = _actor(by)
    _check_act(words, "retire")
    reason = _text(reason, "the reason for retiring")
    with write(store):
        _ruling_in_force(store, rec_id)
        _check_record(store, words, rec_id)
        return _propose_text(
            store,
            rec_id,
            "retire",
            reason,
            "",
            actor,
            _proposed_in(store, proposed_in),
            _words_id(store, words),
        )


def _decide_text(store, pending, status, words_id, actor):
    rec_id = pending["rec_id"]
    before = _row(store, "rulings", rec_id, "ruling")
    store.conn.execute(
        "UPDATE ruling_texts SET status=?, decided_words=?, decided_at=? "
        "WHERE text_id=?",
        (status, words_id, now_iso(), pending["text_id"]),
    )
    action = pending["action"]
    if status == "approved":
        if action == "create":
            state, version = "in-force", before["version"]
        elif action == "amend":
            state, version = "in-force", before["version"] + 1
        else:
            state, version = "retired", before["version"]
    else:
        state = "rejected" if action == "create" else before["state"]
        version = before["version"]
    store.conn.execute(
        "UPDATE rulings SET state=?, version=? WHERE rec_id=?", (state, version, rec_id)
    )
    after = _row(store, "rulings", rec_id, "ruling")
    _event(
        store,
        rec_id,
        "approve" if status == "approved" else "reject",
        actor,
        words_id=words_id,
        before={**before, "text": pending["text_id"]},
        after={**after, "text": pending["text_id"], "action": action},
    )
    return pending


def _expected_pending(store, rec_id, text_id):
    """The pending text of `rec_id`, which must be `text_id`: the text the
    user saw when approving or rejecting."""
    _whole_number(text_id, "text_id, the id of the text the user saw,")
    _row(store, "rulings", rec_id, "ruling")
    pending = _pending_text(store, rec_id)
    current = None if pending is None else pending["text_id"]
    if current != text_id:
        raise ResearchError(
            "CONFLICT",
            f"the pending text of {rec_id} is "
            + ("none" if current is None else str(current))
            + f", not {text_id}; the user did not see the current text",
            exit_code=5,
            remediation="show the user the pending text and ask again",
            details={"expected": text_id, "pending": current},
        )
    return pending


def _merged(store, rec_id):
    """The retire texts the merge of `rec_id` proposed (its `merge` events)
    that still wait for the user."""
    texts = []
    for (after,) in store.conn.execute(
        "SELECT after FROM record_events WHERE rec_id=? AND action='merge' "
        "ORDER BY seq",
        (rec_id,),
    ).fetchall():
        item = json.loads(after or "{}")
        row = store.conn.execute(
            "SELECT * FROM ruling_texts WHERE text_id=? AND rec_id=? "
            "AND action='retire' AND status='proposed'",
            (item.get("text"), item.get("ruling")),
        ).fetchone()
        if row is not None:
            texts.append(dict(row))
    return texts


def merges(store, rec_id):
    """The Rulings that approving the pending `create` text of `rec_id`
    retires (its merge's retire texts still waiting), in order; none for
    another pending text."""
    pending = _pending_text(store, rec_id)
    if pending is None or pending["action"] != "create":
        return []
    return [text["rec_id"] for text in _merged(store, rec_id)]


def merged_into(store, rec_id):
    """The Ruling whose pending merge proposed the pending retire text of
    `rec_id` (that merge's `create` text still waits for the user), or None.
    Such a retire text is settled with the merge (3.5)."""
    pending = _pending_text(store, rec_id)
    if pending is None or pending["action"] != "retire":
        return None
    for (merger,) in store.conn.execute(
        "SELECT rec_id FROM record_events WHERE action='merge' "
        "AND json_extract(after, '$.text')=? AND json_extract(after, '$.ruling')=? "
        "ORDER BY seq",
        (pending["text_id"], rec_id),
    ).fetchall():
        if (_pending_text(store, merger) or {}).get("action") == "create":
            return merger
    return None


def _check_not_merging(store, rec_id, words):
    """A page click does not settle a retire text that a pending merge
    proposed: the user approves or rejects the merge itself (MERGE_PENDING).
    A quote or a terminal choice settles it on its own."""
    if not (isinstance(words, Words) and words.kind == "page"):
        return
    merger = merged_into(store, rec_id)
    if merger is not None:
        raise ResearchError(
            "MERGE_PENDING",
            f"the pending retire text of {rec_id} belongs to the merge into "
            f"{merger}, which waits for the user",
            exit_code=5,
            remediation=f"approve or reject the merge on the card of {merger}",
            details={"mergedInto": merger},
        )


def _unmerge(store, text, why):
    """A merge's retire text rejected or withdrawn on its own: the merging
    Ruling no longer supersedes that Ruling."""
    if text["action"] != "retire":
        return
    for (merger,) in store.conn.execute(
        "SELECT rec_id FROM record_events WHERE action='merge' "
        "AND json_extract(after, '$.text')=? AND json_extract(after, '$.ruling')=?",
        (text["text_id"], text["rec_id"]),
    ).fetchall():
        row = live_link(store, merger, "supersedes", text["rec_id"])
        if row is not None:
            _unlink(store, row, "system", why)


def _check_ruling_text_target(store, words, rec_id, pending):
    """A choice on a Ruling's pending text names that Ruling. A create or
    amend text names it by itself unless the dialog names another Ruling
    and not this one (`_check_text_binds`). A retire text does
    not (the retire texts of one merge are all "merged into <id>", and two
    reasons may be the same): the dialog shows the Ruling's id or its text
    in force (CHOICE_TEXT_MISMATCH otherwise)."""
    if not isinstance(words, Words) or words.kind != "choice":
        return
    if pending["action"] != "retire":
        _check_text_binds(words, rec_id, pending["body"])
        return
    in_force = ruling(store, rec_id)["text"]
    _check_target(words, rec_id, *([in_force["body"]] if in_force else []))


def approve_ruling(store, rec_id, *, text_id, by):
    """The user approves the pending text `text_id` (the one the user saw;
    another pending text is a CONFLICT). Approving a merging Ruling's
    `create` approves the retire texts its merge proposed, on the same words.
    A choice must show the pending text verbatim, name the Ruling
    (`_check_ruling_text_target`) and, for a merge, name each Ruling the
    merge retires (CHOICE_TEXT_MISMATCH). A page click on a retire text of
    a pending merge is refused (MERGE_PENDING): the merge settles it."""
    actor, words = _user_only(by, "approves a ruling's text")
    with write(store):
        pending = _expected_pending(store, rec_id, text_id)
        _check_not_merging(store, rec_id, words)
        merged = _merged(store, rec_id) if pending["action"] == "create" else []
        _check_act(words, "approve", pending["body"])
        _check_ruling_text_target(store, words, rec_id, pending)
        _check_choice_names(words, [text["rec_id"] for text in merged])
        words_id = record_words(store, words)
        _decide_text(store, pending, "approved", words_id, actor)
        for text in merged:
            _decide_text(store, text, "approved", words_id, actor)
        return ruling(store, rec_id)


def reject_ruling(store, rec_id, *, text_id, by):
    """The user rejects the pending text `text_id` (as for approval). A
    rejected `create` rejects the Ruling and the retire texts its merge
    proposed, and its `supersedes` links are marked removed; a rejected
    retire text of a merge takes that Ruling out of the merge (not on a
    page click: MERGE_PENDING, as for approval). A choice shows the pending
    text and names the Ruling, as for approval."""
    actor, words = _user_only(by, "rejects a ruling's text")
    with write(store):
        pending = _expected_pending(store, rec_id, text_id)
        _check_not_merging(store, rec_id, words)
        _check_act(words, "reject", pending["body"])
        _check_ruling_text_target(store, words, rec_id, pending)
        words_id = record_words(store, words)
        _decide_text(store, pending, "rejected", words_id, actor)
        if pending["action"] == "create":
            for text in _merged(store, rec_id):
                _decide_text(store, text, "rejected", words_id, actor)
            _drop_supersedes(store, rec_id, f"{rec_id} was rejected")
        else:
            _unmerge(store, pending, f"the retirement of {rec_id} was rejected")
        return ruling(store, rec_id)


def _withdraw_text(store, pending, actor, words_id):
    rec_id = pending["rec_id"]
    before = _row(store, "rulings", rec_id, "ruling")
    store.conn.execute(
        "UPDATE ruling_texts SET status='withdrawn' WHERE text_id=?",
        (pending["text_id"],),
    )
    if pending["action"] == "create":
        store.conn.execute(
            "UPDATE rulings SET state='rejected' WHERE rec_id=?", (rec_id,)
        )
    _event(
        store,
        rec_id,
        "withdraw",
        actor,
        words_id=words_id,
        before={**before, "text": pending["text_id"]},
        after={**_row(store, "rulings", rec_id, "ruling"), "text": pending["text_id"]},
    )


def withdraw_ruling_text(store, rec_id, *, by):
    """Withdraw the pending text: the agent that proposed it, or the user.

    A withdrawn `create` leaves the Ruling `rejected` (never in force),
    withdraws the retire texts its merge proposed and marks its `supersedes`
    links removed; a withdrawn retire text of a merge takes that Ruling out
    of the merge.
    """
    actor, words = _actor(by)
    _check_act(words, "withdraw")
    with write(store):
        pending = _pending_text(store, rec_id)
        if pending is None:
            raise _conflict(f"{rec_id} has no pending text")
        _check_record(store, words, rec_id)
        if words is None and pending["proposed_by"] != actor:
            raise _words_required(
                f"the pending text of {rec_id} was proposed by "
                f"{pending['proposed_by']}; only that agent or the user withdraws it"
            )
        words_id = _words_id(store, words)
        merged = _merged(store, rec_id) if pending["action"] == "create" else []
        _withdraw_text(store, pending, actor, words_id)
        for text in merged:
            _withdraw_text(store, text, actor, words_id)
        if pending["action"] == "create":
            _drop_supersedes(store, rec_id, f"{rec_id} was withdrawn")
        else:
            _unmerge(store, pending, f"the retirement of {rec_id} was withdrawn")
        return ruling(store, rec_id)


def ruling(store, rec_id):
    """A Ruling with its text in force (or None) and its pending text (or None)."""
    row = _row(store, "rulings", rec_id, "ruling")
    texts = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM ruling_texts WHERE rec_id=? ORDER BY seq", (rec_id,)
        )
    ]
    in_force = None
    if row["state"] == "in-force":
        approved = [
            t for t in texts if t["status"] == "approved" and t["action"] != "retire"
        ]
        in_force = approved[-1] if approved else None
    pending = next((t for t in texts if t["status"] == "proposed"), None)
    return {**row, "text": in_force, "pending": pending, "texts": texts}


# ---- Decisions (4.2) ----------------------------------------------------------------


def _decision(store, rec_id):
    return _row(store, "method_decisions", rec_id, "decision")


def _option(store, rec_id, label):
    row = store.conn.execute(
        "SELECT * FROM decision_options WHERE rec_id=? AND label=?", (rec_id, label)
    ).fetchone()
    if row is None:
        raise _not_found(f"{rec_id} has no option {label!r}")
    return dict(row)


def _insert_option(store, rec_id, option):
    if isinstance(option, (tuple, list)):
        option = dict(zip(("label", "text"), option, strict=True))
    label = _text(option.get("label"), "an option's label")
    text = _text(option.get("text"), f"option {label}'s text")
    if store.conn.execute(
        "SELECT 1 FROM decision_options WHERE rec_id=? AND label=?", (rec_id, label)
    ).fetchone():
        raise _conflict(f"{rec_id} already has an option {label!r}")
    cur = store.conn.execute(
        "INSERT INTO decision_options(rec_id, label, text, description, recommended, "
        "added_at) VALUES(?,?,?,?,?,?)",
        (
            rec_id,
            label,
            text,
            option.get("description") or "",
            1 if option.get("recommended") else 0,
            now_iso(),
        ),
    )
    return cur.lastrowid


def _answer(
    store, rec_id, outcome, decided_by, *, option_id=None, words_id=None, reasons=""
):
    cur = store.conn.execute(
        "INSERT INTO decision_answers(rec_id, outcome, option_id, decided_by, "
        "words_id, reasons, at) VALUES(?,?,?,?,?,?,?)",
        (rec_id, outcome, option_id, decided_by, words_id, reasons or "", now_iso()),
    )
    return cur.lastrowid


def _clear_marks(store, rec_id, answer_id):
    store.conn.execute(
        "UPDATE review_marks SET cleared_by_answer=?, cleared_at=? "
        "WHERE rec_id=? AND cleared_at IS NULL",
        (answer_id, now_iso(), rec_id),
    )


def _last_decided_by(store, row):
    """Who decided the Decision `row` (a `method_decisions` row): its
    `decided_by` while it is decided or under review, the one it had when it
    was superseded while it is superseded, else None."""
    if row["status"] in ("decided", "review"):
        return row["decided_by"]
    if row["status"] != "superseded":
        return None
    found = store.conn.execute(
        "SELECT before FROM record_events WHERE rec_id=? AND action='supersede' "
        "ORDER BY seq DESC LIMIT 1",
        (row["rec_id"],),
    ).fetchone()
    return None if found is None else json.loads(found[0]).get("decided_by")


def _supersede_by(store, rec_id, decided_by):
    """The decided Decision `rec_id` takes the place of the decided Decisions it
    supersedes. A Decision with a live `supersedes` link to a Decision the
    user decided, whether that one is in force or already superseded (by
    `rec_id` before it was reopened, or by another), is decided by the user
    only: any other `decided_by` is refused, which rolls back the whole act."""
    for (old,) in store.conn.execute(
        "SELECT l.dst FROM links l JOIN records r ON r.rec_id=l.dst WHERE l.src=? "
        "AND l.rel='supersedes' AND l.removed_at IS NULL AND r.kind='decision'",
        (rec_id,),
    ).fetchall():
        before = _decision(store, old)
        if _last_decided_by(store, before) == "user" and decided_by != "user":
            raise _words_required(
                f"{rec_id} supersedes {old}, which the user decided; only the "
                f"user's answer decides {rec_id}",
                "ask the user to answer the new Decision",
            )
        if before["status"] not in ("decided", "review"):
            continue
        answer_id = _answer(
            store, old, "superseded", "system", reasons=f"superseded by {rec_id}"
        )
        _clear_marks(store, old, answer_id)
        after = _bump(
            store,
            "method_decisions",
            old,
            status="superseded",
            chosen=None,
            decided_by=None,
        )
        _event(store, old, "supersede", "system", before=before, after=after)


def _decide(
    store,
    rec_id,
    label,
    decided_by,
    outcome,
    actor,
    *,
    words_id=None,
    reasons=None,
    method_ref=None,
    action="decide",
):
    before = _decision(store, rec_id)
    option = _option(store, rec_id, label)
    answer_id = _answer(
        store,
        rec_id,
        outcome,
        decided_by,
        option_id=option["option_id"],
        words_id=words_id,
        reasons=reasons,
    )
    _clear_marks(store, rec_id, answer_id)
    values = dict(status="decided", chosen=option["option_id"], decided_by=decided_by)
    if reasons:
        values["reasons"] = reasons
    if method_ref is not None:
        values["method_ref"] = method_ref
    if decided_by == "user":
        # method_ref names the published method an agent default followed; a
        # Decision the user answered rests on the user's words instead.
        values["method_ref"] = ""
    after = _bump(store, "method_decisions", rec_id, **values)
    _event(store, rec_id, action, actor, words_id=words_id, before=before, after=after)
    _supersede_by(store, rec_id, decided_by)
    return decision(store, rec_id)


def new_decision(
    store,
    *,
    title,
    question,
    options,
    by,
    allow_single=False,
    reasons="",
    raised_in=(),
    depends_on=(),
    supersedes=(),
):
    """A new Decision, `open`, with at least two options (one with allow_single).

    options: dicts {label, text, description?, recommended?} or (label, text).
    """
    actor, words = _actor(by)
    title = _text(title, "the decision's title")
    question = _text(question, "the decision's question")
    _check_act(words, "create", question)
    options = list(options or ())
    if len(options) < (1 if allow_single else 2):
        raise _usage(
            "a decision has at least two options",
            "add another option, or allow a single option explicitly",
            code="DECISION_OPTIONS",
        )
    with write(store):
        words_id = _words_id(store, words)
        rec_id = _new_record(store, "decision", title, actor)
        store.conn.execute(
            "INSERT INTO method_decisions(rec_id, title, question, reasons) "
            "VALUES(?,?,?,?)",
            (rec_id, title, question, reasons or ""),
        )
        for option in options:
            _insert_option(store, rec_id, option)
        _event(
            store,
            rec_id,
            "create",
            actor,
            words_id=words_id,
            after=decision(store, rec_id),
        )
        _link_all(store, rec_id, "raised-in", raised_in, actor)
        _link_all(store, rec_id, "depends-on", depends_on, actor)
        for old in supersedes or ():
            # The link rests on the user's words of the creation only where
            # they name the Decision it replaces (spec 16 items 65, 80).
            named = words is not None and _names_id(_naming_texts(words), old)
            _link(
                store,
                rec_id,
                "supersedes",
                old,
                actor,
                words_id=words_id if named else None,
            )
        return rec_id


def add_option(store, rec_id, *, label, text, by, description="", recommended=False):
    """Another option on an open Decision or one under review."""
    actor, words = _actor(by)
    _check_act(words, "option-add")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("open", "review"), "adding an option")
        _check_record(store, words, rec_id)
        option_id = _insert_option(
            store,
            rec_id,
            dict(
                label=label, text=text, description=description, recommended=recommended
            ),
        )
        after = _bump(store, "method_decisions", rec_id)
        _event(
            store,
            rec_id,
            "option-add",
            actor,
            words_id=_words_id(store, words),
            before=row,
            after={**after, "option": option_id},
        )
        return option_id


def _pending_supersedes(store, rec_id):
    """The Decisions the user decided that `rec_id` supersedes by a live link
    an agent added (without the user's words) that is not in effect: the
    target is not superseded by `rec_id` (`_agent_link_in_effect`). It may
    be decided, under review, or superseded by another Decision."""
    pending = []
    for link in store.conn.execute(
        "SELECT l.* FROM links l JOIN records r ON r.rec_id=l.dst WHERE l.src=? "
        "AND l.rel='supersedes' AND l.removed_at IS NULL AND r.kind='decision' "
        "ORDER BY l.link_id",
        (rec_id,),
    ).fetchall():
        if _link_words(store, link["link_id"]):
            continue
        if _agent_link_in_effect(store, rec_id, link["dst"]):
            continue
        if _last_decided_by(store, _decision(store, link["dst"])) == "user":
            pending.append(link["dst"])
    return pending


def will_supersede(store, rec_id):
    """The Decisions the user decided that the user's answer, keep or change
    of `rec_id` takes out of force through a link without the user's words:
    `_pending_supersedes`, the ids `_check_supersedes_shown` requires."""
    return _pending_supersedes(store, rec_id)


def _check_supersedes_shown(store, rec_id, words):
    """The user's answer, keep or change of `rec_id` takes the Decisions of
    `_pending_supersedes` out of force, so the user's words name each of
    them as a whole id: the dialog of a choice, the text of a quote, or what
    the page showed with a page click, its card's text and the buttons and
    records it listed (SUPERSEDE_NOT_SHOWN, exit 7, otherwise)."""
    if not isinstance(words, Words):
        return
    texts = _naming_texts(words)
    missing = [
        old for old in _pending_supersedes(store, rec_id) if not _names_id(texts, old)
    ]
    if missing:
        names = ", ".join(missing)
        remediation = (
            f"ask the user again with a dialog that shows both {rec_id} itself "
            f"and {names} (a dialog that names another Decision binds {rec_id} "
            f"only by its own id), or quote words that name {names}"
        )
        # The other way out only where the agent may take its link away: a
        # link that keeps a Decision superseded is removed on the user's words.
        if not any(_supersedes_in_effect(store, rec_id, old) for old in missing):
            remediation += (
                f"; or remove the agent's link {rec_id} supersedes {names}, "
                "which has not taken effect, and submit the same answer"
            )
        raise ResearchError(
            "SUPERSEDE_NOT_SHOWN",
            f"answering {rec_id} supersedes {names}, which the user decided, and "
            f"the user's words do not name {names}",
            exit_code=7,
            remediation=remediation,
            details={"supersedes": missing},
        )


def answer_decision(store, rec_id, option, *, by, reasons=""):
    """The user's answer: decides an open Decision, or keeps or changes one
    under review (an agent-default one becomes the user's). `reasons` is the
    agent's note, not the user's words. A choice must select `option` and no
    other option of the Decision (CHOICE_MISMATCH). An answer, keep or
    change that takes a Decision the user decided out of force through an
    agent's link not in effect names that Decision
    (`_check_supersedes_shown`)."""
    actor, words = _user_only(by, "answers a decision")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("open", "review"), "an answer")
        _option(store, rec_id, option)
        _check_act(words, option)
        _check_choice_option(store, rec_id, words, option)
        _check_record(store, words, rec_id)
        _check_supersedes_shown(store, rec_id, words)
        words_id = record_words(store, words)
        if row["status"] == "open":
            outcome = "decided"
        else:
            chosen = _option(store, rec_id, option)["option_id"]
            outcome = "kept" if chosen == row["chosen"] else "changed"
        return _decide(
            store,
            rec_id,
            option,
            "user",
            outcome,
            actor,
            words_id=words_id,
            reasons=reasons,
            action={"decided": "answer", "kept": "keep", "changed": "change"}[outcome],
        )


def request_decision_options(store, rec_id, *, by):
    """Record user feedback on an open Decision and leave its choice pending."""
    actor, words = _user_only(by, "requests more decision options")
    if not _filled(words.quote):
        raise _words_required(
            "requesting more decision options needs the user's feedback"
        )
    with write(store):
        before = _decision(store, rec_id)
        _state(before, ("open",), "requesting more options")
        _check_act(words, "request-options")
        _check_record(store, words, rec_id)
        words_id = record_words(store, words)
        after = _bump(store, "method_decisions", rec_id)
        _event(
            store,
            rec_id,
            "request-options",
            actor,
            words_id=words_id,
            before=before,
            after=after,
        )


def default_decision(store, rec_id, option, *, method_ref, reasons, by):
    """An agent decides a minor design point by following a published method.

    A Decision that supersedes a Decision the user decided is refused: only
    the user's answer takes the user's Decision out of force."""
    actor = _agent_only(by, "an agent-default decision")
    method_ref = _text(method_ref, "the published method followed (method_ref)")
    reasons = _text(reasons, "the reasons")
    with write(store):
        _state(_decision(store, rec_id), ("open",), "an agent-default decision")
        return _decide(
            store,
            rec_id,
            option,
            "agent-default",
            "decided",
            actor,
            reasons=reasons,
            method_ref=method_ref,
            action="default",
        )


def _mark(store, rec_id, reason, source, marked_by):
    """A review mark, once per (record, source, reason) while uncleared."""
    if store.conn.execute(
        "SELECT 1 FROM review_marks WHERE rec_id=? AND source IS ? AND reason=? "
        "AND cleared_at IS NULL",
        (rec_id, source, reason),
    ).fetchone():
        return None
    cur = store.conn.execute(
        "INSERT INTO review_marks(rec_id, reason, source, marked_by, marked_at) "
        "VALUES(?,?,?,?,?)",
        (rec_id, reason, source, marked_by, now_iso()),
    )
    return cur.lastrowid


def _flag(store, rec_id, reason, source, actor):
    row = _decision(store, rec_id)
    _state(row, ("decided", "review"), "a review mark")
    mark = _mark(store, rec_id, reason, source, actor)
    after = row
    if row["status"] == "decided":
        after = _bump(store, "method_decisions", rec_id, status="review")
    if mark is not None or after is not row:
        _event(
            store,
            rec_id,
            "flag",
            actor,
            before=row,
            after={**after, "mark": mark, "reason": reason, "source": source},
        )
    return mark


def flag_decision(store, rec_id, *, reason, by, source=None):
    """An agent puts a decided Decision under review, with a reason and the
    Finding (or plan) that prompted it. A Decision the user decided comes
    under review only on a new recorded Finding (4.2): `source` is then a
    Finding that is not retracted (REVIEW_NEEDS_FINDING otherwise)."""
    actor = _agent_only(by, "flagging a decision for review")
    reason = _text(reason, "the reason for the review")
    with write(store):
        if source is not None and _kind(store, source) not in ("finding", "plan"):
            raise _usage("a review is prompted by a finding or a plan")
        if _decision(store, rec_id)["decided_by"] == "user" and not (
            source is not None
            and _kind(store, source) == "finding"
            and not _retracted(store, source)
        ):
            raise ResearchError(
                "REVIEW_NEEDS_FINDING",
                f"{rec_id} was decided by the user; an agent puts it under review "
                "only on a recorded Finding",
                exit_code=2,
                remediation="record the Finding (finding add), then flag with "
                "--source FND-...",
            )
        _flag(store, rec_id, reason, source, actor)
        return decision(store, rec_id)


def keep_decision(store, rec_id, *, by, reasons=""):
    """An agent ends the review of its own agent-default Decision, keeping it."""
    actor = _agent_only(by, "keeping an agent-default decision")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("review",), "keeping")
        _agent_default(row)
        label = store.conn.execute(
            "SELECT label FROM decision_options WHERE option_id=?", (row["chosen"],)
        ).fetchone()[0]
        return _decide(
            store,
            rec_id,
            label,
            "agent-default",
            "kept",
            actor,
            reasons=reasons,
            action="keep",
        )


def change_decision(store, rec_id, option, *, reasons, by, method_ref=None):
    """An agent ends the review of its own agent-default Decision with another
    option."""
    actor = _agent_only(by, "changing an agent-default decision")
    reasons = _text(reasons, "the reasons")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("review",), "changing")
        _agent_default(row)
        if _option(store, rec_id, option)["option_id"] == row["chosen"]:
            raise _conflict(f"{option} is already chosen; keep the decision instead")
        return _decide(
            store,
            rec_id,
            option,
            "agent-default",
            "changed",
            actor,
            reasons=reasons,
            method_ref=method_ref,
            action="change",
        )


def _agent_default(row):
    if row["decided_by"] != "agent-default":
        raise _words_required(
            f"{row['rec_id']} was decided by the user; only the user answers it",
            "relay the user's answer",
        )


def reopen_decision(store, rec_id, *, by, reasons=""):
    """Back to `open`: the user any Decision, an agent only an agent-default one.

    The `decision_answers` row of an agent's reopen has `decided_by` set to
    'agent-default', meaning "an agent acted"; the column allows no other
    value for an agent."""
    actor, words = _actor(by)
    _check_act(words, "reopen")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("decided", "review"), "reopening")
        if words is None:
            _agent_default(row)
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        answer_id = _answer(
            store,
            rec_id,
            "reopened",
            "user" if words else "agent-default",
            words_id=words_id,
            reasons=reasons,
        )
        _clear_marks(store, rec_id, answer_id)
        after = _bump(
            store,
            "method_decisions",
            rec_id,
            status="open",
            chosen=None,
            decided_by=None,
        )
        _event(
            store, rec_id, "reopen", actor, words_id=words_id, before=row, after=after
        )
        return decision(store, rec_id)


def withdraw_decision(store, rec_id, *, by, reason=""):
    """An open Decision whose question no longer stands: the user, or an agent
    with a reason. Its `supersedes` links to Decisions and archive records
    are marked removed, and each Decision it superseded that no other
    Decision holds is decided again (`_restore`). The Decision also lets go
    of the Questions converted into it, whether or not it was ever decided:
    the link is marked removed and a Question no other Decision supersedes is
    `open` again. An agent's withdrawal writes
    `decision_answers.decided_by='agent-default'`, as for a reopen."""
    actor, words = _actor(by)
    _check_act(words, "withdraw")
    if words is None:
        reason = _text(reason, "the reason for withdrawing")
    with write(store):
        row = _decision(store, rec_id)
        _state(row, ("open",), "withdrawing")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        _answer(
            store,
            rec_id,
            "withdrawn",
            "user" if words else "agent-default",
            words_id=words_id,
            reasons=reason,
        )
        after = _bump(store, "method_decisions", rec_id, status="withdrawn")
        _event(
            store,
            rec_id,
            "withdraw",
            actor,
            words_id=words_id,
            before=row,
            after={**after, "reason": reason},
        )
        why = f"{rec_id} was withdrawn"
        superseded = [
            r[0]
            for r in store.conn.execute(
                "SELECT l.dst FROM links l JOIN records r ON r.rec_id=l.dst "
                "WHERE l.src=? AND l.rel='supersedes' AND l.removed_at IS NULL "
                "AND r.kind='decision' ORDER BY l.link_id",
                (rec_id,),
            )
        ]
        _drop_supersedes(store, rec_id, why, kinds=("decision", "archive"))
        for old in superseded:
            _restore(store, old, why)
        _release_questions(store, rec_id, why)
        return decision(store, rec_id)


def _release_questions(store, rec_id, why):
    """The Questions converted into the Decision `rec_id`, which was
    withdrawn: the links are marked removed, and a converted Question that
    no other Decision supersedes is `open` again (a `reopen` event by
    'system')."""
    for row in store.conn.execute(
        "SELECT l.* FROM links l JOIN records r ON r.rec_id=l.dst WHERE l.src=? "
        "AND l.rel='supersedes' AND l.removed_at IS NULL AND r.kind='question' "
        "ORDER BY l.link_id",
        (rec_id,),
    ).fetchall():
        _unlink(store, row, "system", why)
        question = question_row(store, row["dst"])
        if (
            question["status"] != "converted"
            or store.conn.execute(
                "SELECT 1 FROM links l JOIN method_decisions d ON d.rec_id=l.src "
                "WHERE l.dst=? AND l.rel='supersedes' AND l.removed_at IS NULL "
                "AND d.status!='withdrawn'",
                (row["dst"],),
            ).fetchone()
        ):
            continue
        after = _bump(
            store, "questions", row["dst"], status="open", closed_by="", closed_at=None
        )
        _event(
            store,
            row["dst"],
            "reopen",
            "system",
            before=question,
            after={**after, "reason": why},
        )


def decision(store, rec_id):
    """A Decision with its options, chosen label, answers and open review marks.

    Who decided it is `decided_by` of the Decision itself (`method_decisions`,
    the current state): 'user', 'agent-default' or None while it is not
    decided. `answers` is the history; there `decided_by='agent-default'` also
    marks an agent's reopen or withdrawal, so a count of the Decisions an
    agent decided by a published method reads the current state only
    (`status='decided'` and `decided_by='agent-default'`), never the answer
    rows."""
    row = _decision(store, rec_id)
    options = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM decision_options WHERE rec_id=? ORDER BY option_id",
            (rec_id,),
        )
    ]
    answers = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM decision_answers WHERE rec_id=? ORDER BY answer_id",
            (rec_id,),
        )
    ]
    marks = [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM review_marks WHERE rec_id=? AND cleared_at IS NULL "
            "ORDER BY mark_id",
            (rec_id,),
        )
    ]
    label = next((o["label"] for o in options if o["option_id"] == row["chosen"]), None)
    return {
        **row,
        "chosen_label": label,
        "options": options,
        "answers": answers,
        "review_marks": marks,
    }


def choice_answer(decision):
    """The answer of `decision` (as `decision` returns it) whose words stand
    behind its current choice, or None: the latest `decided`, `kept` or
    `changed` answer. A restore's `kept` answer by 'system' (`_restore`)
    gives back the choice an earlier answer made and holds no words, so the
    answer before it is the one returned."""
    for answer in reversed(decision["answers"]):
        if answer["outcome"] == "kept" and answer["decided_by"] == "system":
            continue
        if answer["outcome"] in ("decided", "kept", "changed"):
            return answer
    return None


# ---- Questions (4.3) ----------------------------------------------------------------


def question_row(store, rec_id):
    """The `questions` row of `rec_id` as a dict (ADDRESS_NOT_FOUND if none)."""
    return _row(store, "questions", rec_id, "question")


def new_question(store, *, text, by, raised_in=()):
    """A new Question, `open`."""
    actor, words = _actor(by)
    text = _text(text, "the question")
    _check_act(words, "create", text)
    with write(store):
        words_id = _words_id(store, words)
        rec_id = _new_record(store, "question", text, actor)
        store.conn.execute(
            "INSERT INTO questions(rec_id, text) VALUES(?,?)", (rec_id, text)
        )
        _event(
            store,
            rec_id,
            "create",
            actor,
            words_id=words_id,
            after=question_row(store, rec_id),
        )
        _link_all(store, rec_id, "raised-in", raised_in, actor)
        return rec_id


def answer_question(store, rec_id, *, answer, by):
    """An agent answers an open Question that a recorded Finding supports or
    contradicts; the answer is one sentence."""
    actor = _agent_only(by, "answering a question")
    answer = _text(answer, "the answer")
    with write(store):
        row = question_row(store, rec_id)
        _state(row, ("open",), "an answer")
        if not store.conn.execute(
            "SELECT 1 FROM links l JOIN findings f ON f.rec_id=l.src WHERE l.dst=? "
            "AND l.rel IN ('supports','contradicts') AND l.removed_at IS NULL "
            "AND f.status='recorded'",
            (rec_id,),
        ).fetchone():
            raise ResearchError(
                "QUESTION_NEEDS_FINDING",
                f"no recorded finding supports or contradicts {rec_id}",
                exit_code=2,
                remediation=f"link a finding to {rec_id} with supports or contradicts",
            )
        after = _bump(
            store,
            "questions",
            rec_id,
            status="answered",
            answer=answer,
            closed_by=actor,
            closed_at=now_iso(),
        )
        _event(store, rec_id, "answer", actor, before=row, after=after)
        return after


def convert_question(store, rec_id, *, to, by):
    """An open Question becomes the Decision `to`, which must be open
    (CONFLICT otherwise) and supersedes it. If `to` is withdrawn (decided
    before or not), the Question is open again (`withdraw_decision`)."""
    actor, words = _actor(by)
    _check_act(words, "convert")
    with write(store):
        row = question_row(store, rec_id)
        _state(row, ("open",), "converting")
        if _kind(store, to) != "decision":
            raise _usage("a question converts into a decision")
        _check_record(store, words, rec_id)
        _check_record(store, words, to)
        status = _decision(store, to)["status"]
        if status != "open":
            raise _conflict(
                f"{to} is {status}; a Question converts only into an open Decision",
                "convert into an open Decision, or make a new one",
            )
        words_id = _words_id(store, words)
        if not live_link(store, to, "supersedes", rec_id):
            _link(store, to, "supersedes", rec_id, actor, words_id=words_id)
        after = _bump(
            store,
            "questions",
            rec_id,
            status="converted",
            closed_by=_closer(actor),
            closed_at=now_iso(),
        )
        _event(
            store,
            rec_id,
            "convert",
            actor,
            words_id=words_id,
            before=row,
            after={**after, "to": to},
        )
        return after


def drop_question(store, rec_id, *, by, reason=""):
    """The user drops an open Question; an agent relaying the user's words
    also writes a reason."""
    actor, words = _user_only(by, "drops a question")
    _check_act(words, "drop")
    if words.relayed_by != "web":
        reason = _text(reason, "the reason for dropping")
    with write(store):
        row = question_row(store, rec_id)
        _state(row, ("open",), "dropping")
        _check_record(store, words, rec_id)
        words_id = record_words(store, words)
        after = _bump(
            store,
            "questions",
            rec_id,
            status="dropped",
            closed_by="user",
            closed_at=now_iso(),
        )
        _event(
            store,
            rec_id,
            "drop",
            actor,
            words_id=words_id,
            before=row,
            after={**after, "reason": reason, "relayed_by": words.relayed_by},
        )
        return after


def reopen_question(store, rec_id, *, by, reason=""):
    """An answered or dropped Question back to `open`."""
    actor, words = _actor(by)
    _check_act(words, "reopen")
    with write(store):
        row = question_row(store, rec_id)
        _state(row, ("answered", "dropped"), "reopening")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        after = _bump(
            store,
            "questions",
            rec_id,
            status="open",
            answer="",
            closed_by="",
            closed_at=None,
        )
        _event(
            store,
            rec_id,
            "reopen",
            actor,
            words_id=words_id,
            before=row,
            after={**after, "reason": reason},
        )
        return after


# ---- Findings (4.4) -----------------------------------------------------------------


SOURCE_OPTIONS = (
    "kind",
    "target",
    "plan_part",
    "version_seq",
    "anchor",
    "title",
    "citation",
    "library",
    "vault_root",
    "note",
    "location",
    "provider",
)


def finding_row(store, rec_id):
    """The `findings` row of `rec_id` as a dict (ADDRESS_NOT_FOUND if none)."""
    return _row(store, "findings", rec_id, "finding")


def add_finding(
    store,
    *,
    statement,
    grade,
    sources,
    by,
    supports=(),
    contradicts=(),
    raised_in=(),
    resolve_plan_material=None,
):
    """An agent records a Finding: one statement, a grade and at least one source.

    sources: dicts with the keys of SOURCE_OPTIONS (`add_source`'s options).
    """
    actor = _agent_only(by, "recording a finding")
    statement = _text(statement, "the finding's statement")
    if grade not in GRADES:
        raise _usage(f"a grade is one of {', '.join(GRADES)}")
    sources = list(sources or ())
    if not sources:
        raise ResearchError(
            "FINDING_NEEDS_SOURCE",
            "a finding cites at least one source",
            exit_code=2,
            remediation="give a source: plan material, a document version, a "
            "markdown file, a Zotero item or an Obsidian note",
        )
    for spec in sources:
        if not isinstance(spec, dict) or not set(spec) <= set(SOURCE_OPTIONS):
            raise _usage(f"a source is a dict with keys among {SOURCE_OPTIONS}")
    with write(store):
        rec_id = _new_record(store, "finding", statement, actor)
        store.conn.execute(
            "INSERT INTO findings(rec_id, statement, grade, recorded_by) "
            "VALUES(?,?,?,?)",
            (rec_id, statement, grade, actor),
        )
        _event(store, rec_id, "record", actor, after=finding_row(store, rec_id))
        for spec in sources:
            _add_source(
                store,
                rec_id,
                actor,
                resolve_plan_material=resolve_plan_material,
                **spec,
            )
        _link_all(store, rec_id, "supports", supports, actor)
        _link_all(store, rec_id, "contradicts", contradicts, actor)
        _link_all(store, rec_id, "raised-in", raised_in, actor)
        return rec_id


def mark_no_consequence(store, rec_id, *, reason, by):
    """An agent marks a Finding a plan's result analysis produced as having no
    consequence for the method, with the reason shown on the page."""
    actor = _agent_only(by, "marking a finding as of no consequence")
    reason = _text(reason, "the reason")
    with write(store):
        row = finding_row(store, rec_id)
        _state(row, ("recorded",), "marking no consequence")
        if not store.conn.execute(
            "SELECT 1 FROM links WHERE dst=? AND rel='produced' AND removed_at IS NULL",
            (rec_id,),
        ).fetchone():
            raise _conflict(
                f"{rec_id} was not produced by a plan; only a result analysis "
                "finding is marked of no consequence",
                code="NOT_A_PLAN_FINDING",
            )
        store.conn.execute(
            "UPDATE findings SET no_consequence=?, no_consequence_by=?, "
            "no_consequence_at=? WHERE rec_id=?",
            (reason, actor, now_iso(), rec_id),
        )
        after = finding_row(store, rec_id)
        _event(store, rec_id, "no-consequence", actor, before=row, after=after)
        return after


def clear_no_consequence(store, rec_id, *, by):
    actor, words = _actor(by)
    _check_act(words, "no-consequence-clear")
    with write(store):
        row = finding_row(store, rec_id)
        if not row["no_consequence"]:
            raise _conflict(f"{rec_id} is not marked of no consequence")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        store.conn.execute(
            "UPDATE findings SET no_consequence='', no_consequence_by=NULL, "
            "no_consequence_at=NULL WHERE rec_id=?",
            (rec_id,),
        )
        after = finding_row(store, rec_id)
        _event(
            store,
            rec_id,
            "no-consequence-clear",
            actor,
            words_id=words_id,
            before=row,
            after=after,
        )
        return after


def retract_finding(store, rec_id, *, reason, by, superseded_by=None):
    """Retract a Finding with a reason; a replacement Finding supersedes it."""
    actor, words = _actor(by)
    _check_act(words, "retract")
    reason = _text(reason, "the reason for retracting")
    with write(store):
        row = finding_row(store, rec_id)
        _state(row, ("recorded",), "retracting")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        store.conn.execute(
            "UPDATE findings SET status='retracted', retract_reason=? WHERE rec_id=?",
            (reason, rec_id),
        )
        if superseded_by is not None:
            _link(store, superseded_by, "supersedes", rec_id, actor, words_id=words_id)
        after = finding_row(store, rec_id)
        _event(
            store,
            rec_id,
            "retract",
            actor,
            words_id=words_id,
            before=row,
            after={**after, "superseded_by": superseded_by},
        )
        return after


# ---- Risks (4.5) --------------------------------------------------------------------


def risk_row(store, rec_id):
    """The `risks` row of `rec_id` as a dict (ADDRESS_NOT_FOUND if none)."""
    return _row(store, "risks", rec_id, "risk")


def add_risk(store, *, statement, fallback, by, depends_on=()):
    """A known risk and its fallback, `open`; `depends_on`: the Decisions it
    hangs on (they come under review when it is realized)."""
    actor, words = _actor(by)
    statement = _text(statement, "the risk")
    _check_act(words, "create", statement)
    fallback = _text(fallback, "the fallback")
    with write(store):
        words_id = _words_id(store, words)
        rec_id = _new_record(store, "risk", statement, actor)
        store.conn.execute(
            "INSERT INTO risks(rec_id, statement, fallback) VALUES(?,?,?)",
            (rec_id, statement, fallback),
        )
        _event(
            store,
            rec_id,
            "create",
            actor,
            words_id=words_id,
            after=risk_row(store, rec_id),
        )
        _link_all(store, rec_id, "depends-on", depends_on, actor)
        return rec_id


def realize_risk(store, rec_id, *, evidence, note, by):
    """An agent records that an open Risk happened, citing the Finding or plan
    that shows it; the Decisions the Risk depends on come under review."""
    actor = _agent_only(by, "recording a realized risk")
    note = _text(note, "the note")
    with write(store):
        row = risk_row(store, rec_id)
        _state(row, ("open",), "realizing")
        if _kind(store, evidence) not in ("finding", "plan"):
            raise _usage("a realized risk cites a finding or a plan")
        after = _bump(store, "risks", rec_id, status="realized", status_note=note)
        _event(
            store,
            rec_id,
            "realize",
            actor,
            before=row,
            after={**after, "evidence": evidence},
        )
        flagged = []
        for (dst,) in store.conn.execute(
            "SELECT l.dst FROM links l JOIN method_decisions d ON d.rec_id=l.dst "
            "WHERE l.src=? AND l.rel='depends-on' AND l.removed_at IS NULL "
            "AND d.status IN ('decided','review') ORDER BY l.dst",
            (rec_id,),
        ).fetchall():
            _flag(store, dst, f"{rec_id} was realized", evidence, "system")
            flagged.append(dst)
        return {**after, "flagged": flagged}


def retire_risk(store, rec_id, *, by, note=""):
    """An open Risk retired: by the user, or an agent with a note."""
    actor, words = _actor(by)
    _check_act(words, "retire")
    if words is None:
        note = _text(note, "the reason for retiring")
    with write(store):
        row = risk_row(store, rec_id)
        _state(row, ("open",), "retiring")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        after = _bump(store, "risks", rec_id, status="retired", status_note=note or "")
        _event(
            store, rec_id, "retire", actor, words_id=words_id, before=row, after=after
        )
        return after


def reopen_risk(store, rec_id, *, by, note=""):
    """A realized or retired Risk back to `open`."""
    actor, words = _actor(by)
    _check_act(words, "reopen")
    with write(store):
        row = risk_row(store, rec_id)
        _state(row, ("realized", "retired"), "reopening")
        _check_record(store, words, rec_id)
        words_id = _words_id(store, words)
        after = _bump(store, "risks", rec_id, status="open", status_note=note or "")
        _event(
            store, rec_id, "reopen", actor, words_id=words_id, before=row, after=after
        )
        return after


# ---- working agreements and glossary terms (4.7) ------------------------------------


def _agreement(store, wa_id):
    row = store.conn.execute(
        "SELECT * FROM working_agreements WHERE wa_id=?", (wa_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no working agreement {wa_id}")
    return dict(row)


def _agreement_view(row):
    return {
        **row,
        "replaces": json.loads(row["replaces_json"]),
        "in_force": row["status"] == "agreed",
    }


def _replaces(store, ids):
    ids = list(ids or ())
    for ident in ids:
        if _kind(store, ident) != "archive":
            raise _usage(
                f"{ident} is not an archived record; an agreement replaces "
                "archived records only"
            )
    return _json(ids)


def propose_agreement(store, *, text, by, note="", replaces=()):
    """A working agreement in the user's own words is `agreed` and in force at
    once; one an agent proposes is `proposed` and not in force. A choice
    shows the agreement's text whole (CHOICE_TEXT_MISMATCH otherwise)."""
    actor, words = _actor(by)
    text = _text(text, "the agreement")
    _check_act(words, "add", text)
    with write(store):
        words_id = _words_id(store, words)
        wa_id = _next_id(store, AGREEMENT_PREFIX)
        at = now_iso()
        store.conn.execute(
            "INSERT INTO working_agreements(wa_id, text, status, proposed_by, "
            "words_id, note, replaces_json, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                wa_id,
                text,
                "agreed" if words else "proposed",
                "user" if words else actor,
                words_id,
                note or "",
                _replaces(store, replaces),
                at,
                at,
            ),
        )
        row = _agreement(store, wa_id)
        _event(
            store,
            wa_id,
            "agree" if words else "propose",
            actor,
            words_id=words_id,
            after=row,
        )
        return _agreement_view(row)


def approve_agreement(store, wa_id, *, expected_text, by):
    """The user agrees to a proposed working agreement; it is in force from now.

    `expected_text`: the agreement's text as the user saw it (an agreement
    has no version number; its text names what was approved). Another text
    is a CONFLICT."""
    actor, words = _user_only(by, "agrees to a working agreement")
    with write(store):
        row = _agreement(store, wa_id)
        if not isinstance(expected_text, str):
            raise _usage(
                "expected_text (the text the user saw) is required",
                "show the user the agreement again",
            )
        if _one_line(expected_text) != _one_line(row["text"]):
            raise ResearchError(
                "CONFLICT",
                f"the text of {wa_id} is not the text the user saw",
                exit_code=5,
                remediation="show the user the current text and ask again",
                details={"expected": expected_text, "current": row["text"]},
            )
        _state({**row, "rec_id": wa_id}, ("proposed",), "agreeing")
        _check_act(words, "approve", row["text"])
        _check_text_binds(words, wa_id, row["text"])
        words_id = record_words(store, words)
        store.conn.execute(
            "UPDATE working_agreements SET status='agreed', words_id=?, updated_at=? "
            "WHERE wa_id=?",
            (words_id, now_iso(), wa_id),
        )
        after = _agreement(store, wa_id)
        _event(store, wa_id, "agree", actor, words_id=words_id, before=row, after=after)
        return _agreement_view(after)


def retire_agreement(store, wa_id, *, by, reason=""):
    """Retire an agreement: the user any; an agent only its own proposal."""
    actor, words = _actor(by)
    with write(store):
        row = _agreement(store, wa_id)
        _state({**row, "rec_id": wa_id}, ("proposed", "agreed"), "retiring")
        if words is None and not (
            row["status"] == "proposed" and row["proposed_by"] == actor
        ):
            raise _words_required(
                f"{wa_id} is {row['status']} and proposed by {row['proposed_by']}; "
                "only the user retires it"
            )
        _check_act(words, "retire" if row["status"] == "agreed" else "reject")
        _check_target(words, wa_id, row["text"])
        words_id = _words_id(store, words)
        store.conn.execute(
            "UPDATE working_agreements SET status='retired', words_id=COALESCE(?, "
            "words_id), updated_at=? WHERE wa_id=?",
            (words_id, now_iso(), wa_id),
        )
        after = _agreement(store, wa_id)
        # As for a term: the agent withdraws its own proposal; the user's
        # words reject a proposed agreement and retire an agreed one.
        if words is None:
            action = "withdraw"
        else:
            action = "reject" if row["status"] == "proposed" else "retire"
        _event(
            store,
            wa_id,
            action,
            actor,
            words_id=words_id,
            before=row,
            after={**after, "reason": reason},
        )
        return _agreement_view(after)


def agreements(store, *, include_retired=False):
    """Working agreements, agreed first; each with `in_force`."""
    rows = [
        _agreement_view(dict(r))
        for r in store.conn.execute("SELECT * FROM working_agreements ORDER BY wa_id")
        if include_retired or r["status"] != "retired"
    ]
    return sorted(rows, key=lambda r: (r["status"] != "agreed", r["wa_id"]))


def _term(store, term_id):
    row = store.conn.execute(
        "SELECT * FROM glossary_terms WHERE id=?", (term_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no glossary term {term_id}")
    return dict(row)


def _term_view(row):
    return {**row, "in_force": row["status"] == "agreed"}


def _term_agreement(words, words_id):
    """(agreed_by, basis_id, basis_quote) for the user's words (3.11)."""
    if words.kind == "page":
        return "user", None, None
    return (
        "relayed",
        f"words:{words_id}",
        words.quote if words.kind == "quote" else None,
    )


def _old_event(store, entity, ident, action, before, after, words):
    """The old model's event, so the existing activity feeds see the change."""
    store.event(
        entity,
        ident,
        action,
        before,
        after,
        actor="gui" if words is not None and words.relayed_by == "web" else None,
    )


def propose_term(store, *, term, definition, by, aliases=()):
    """A project-level glossary term: in the user's own words `agreed` at once;
    from an agent `proposed` and not in force. A choice shows the term, its
    definition and each alias whole (CHOICE_TEXT_MISMATCH otherwise)."""
    actor, words = _actor(by)
    term = " ".join(_text(term, "the term").split())
    definition = _text(definition, "the definition")
    alias_list = [" ".join(a.split()) for a in aliases or () if _filled(a)]
    _check_act(words, "add", term, definition, *alias_list)
    key = term_key(term)
    with write(store):
        twin = store.conn.execute(
            "SELECT id, status FROM glossary_terms WHERE topic_id IS NULL AND "
            "term_key=? AND status!='retired'",
            (key,),
        ).fetchone()
        if twin is not None:
            raise _conflict(
                f"the term {term!r} is already {twin[1]} as {twin[0]}",
                "agree to or retire that entry instead",
            )
        words_id = _words_id(store, words)
        number = (
            store.conn.execute(
                "SELECT COALESCE(MAX(number),0) FROM glossary_terms"
            ).fetchone()[0]
            + 1
        )
        term_id = f"TERM-{number:04d}"
        at = now_iso()
        agreed_by = basis_id = basis_quote = None
        if words is not None:
            agreed_by, basis_id, basis_quote = _term_agreement(words, words_id)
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
                definition,
                json.dumps(alias_list, ensure_ascii=False),
                "agreed" if words else "proposed",
                "user" if words else actor,
                agreed_by,
                basis_id,
                basis_quote,
                store.next_user_rev() if words else 0,
                at,
                at,
                at if words else None,
                words_id,
            ),
        )
        row = _term(store, term_id)
        action = "agree" if words else "propose"
        _event(store, term_id, action, actor, words_id=words_id, after=row)
        _old_event(store, "glossary", term_id, action, None, row, words)
        return _term_view(row)


def agree_term(store, term_id, *, expected_version, by, definition=None):
    """The user agrees to a proposed glossary term; it is in force from now.

    `expected_version`: the term's version the user saw; another version is
    a CONFLICT, as in the glossary's own agree. The methodology glossary is
    the project-level one: a topic's term is refused (USAGE_BAD_OPTION).
    `definition`: the user's own wording, which becomes the term's
    definition; only on a page click `edit-agree` whose quote is that text
    as typed (USAGE_BAD_OPTION otherwise)."""
    actor, words = _user_only(by, "agrees to a glossary term")
    if definition is not None:
        if not (
            words.kind == "page"
            and words.selected == ("edit-agree",)
            and words.quote is not None
            and words.quote == definition
        ):
            raise _usage(
                "a term is agreed in the user's own wording only on the page's "
                "edit-agree, with the definition typed as the user's words",
                "agree to the term as proposed, or ask the agent to propose "
                "the user's wording",
            )
        from expnote.research import glossary

        definition = glossary._definition(definition)
    with write(store):
        row = _term(store, term_id)
        if row["topic_id"] is not None:
            raise _usage(
                f"{term_id} is a term of topic {row['topic_id']}; the methodology "
                "glossary agrees project-level terms only",
                "the user agrees a topic's term on the topic page, or you record "
                "it with the user's words as basis in respond's glossary",
            )
        _whole_number(expected_version, "expected_version, the version the user saw,")
        if row["version"] != expected_version:
            raise ResearchError(
                "CONFLICT",
                f"{term_id} changed (version {row['version']}); show the user the "
                "current term before agreeing",
                exit_code=5,
                remediation="show the user the current term and ask again",
                details={"expected": expected_version, "current": row["version"]},
            )
        _state({**row, "rec_id": term_id}, ("proposed",), "agreeing")
        _check_act(words, "agree", row["definition"])
        _check_text_binds(words, term_id, row["definition"])
        words_id = record_words(store, words)
        agreed_by, basis_id, basis_quote = _term_agreement(words, words_id)
        at = now_iso()
        store.conn.execute(
            "UPDATE glossary_terms SET status='agreed', definition=?, agreed_by=?, "
            "basis_id=?, basis_quote=?, words_id=?, agreed_at=?, user_rev=?, "
            "updated_at=?, version=version+1 WHERE id=?",
            (
                row["definition"] if definition is None else definition,
                agreed_by,
                basis_id,
                basis_quote,
                words_id,
                at,
                store.next_user_rev(),
                at,
                term_id,
            ),
        )
        after = _term(store, term_id)
        _event(
            store, term_id, "agree", actor, words_id=words_id, before=row, after=after
        )
        _old_event(store, "glossary", term_id, "agree", row, after, words)
        return _term_view(after)


def retire_term(store, term_id, *, by, reason=""):
    """Retire a term: the user any; an agent only its own proposal. The
    user's words of the act become the term's `words_id` (the words that
    agreed it stay reachable through its `agree` event)."""
    actor, words = _actor(by)
    with write(store):
        row = _term(store, term_id)
        _state({**row, "rec_id": term_id}, ("proposed", "agreed"), "retiring")
        if words is None and not (
            row["status"] == "proposed" and row["proposed_by"] == actor
        ):
            raise _words_required(
                f"{term_id} is {row['status']} and proposed by {row['proposed_by']}; "
                "only the user retires it"
            )
        _check_act(words, "retire" if row["status"] == "agreed" else "reject")
        _check_target(words, term_id, row["definition"])
        words_id = _words_id(store, words)
        at = now_iso()
        if words is None:
            default = "withdrawn by the agent"
        elif row["status"] == "proposed":
            default = "rejected by the user"
        else:
            default = "retired by the user"
        note = (reason or "").strip() or default
        # The user's words of a reject or retire become the term's words, as
        # for an agreement; the agree words stay in the term's events.
        store.conn.execute(
            "UPDATE glossary_terms SET status='retired', retired_reason=?, "
            "retired_at=?, user_rev=?, updated_at=?, version=version+1, "
            "words_id=COALESCE(?, words_id) WHERE id=?",
            (
                note,
                at,
                store.next_user_rev() if words else row["user_rev"],
                at,
                words_id,
                term_id,
            ),
        )
        after = _term(store, term_id)
        action = (
            "withdraw"
            if words is None
            else ("reject" if row["status"] == "proposed" else "retire")
        )
        _event(
            store, term_id, action, actor, words_id=words_id, before=row, after=after
        )
        _old_event(store, "glossary", term_id, action, row, after, words)
        return _term_view(after)


def terms(store, *, include_retired=False):
    """Project-level glossary terms, agreed first; each with `in_force`."""
    rows = [
        _term_view(dict(r))
        for r in store.conn.execute(
            "SELECT * FROM glossary_terms WHERE topic_id IS NULL ORDER BY number"
        )
        if include_retired or r["status"] != "retired"
    ]
    return sorted(rows, key=lambda r: (r["status"] != "agreed", r["number"]))


# ---- rounds (4.8) -------------------------------------------------------------------


def close_round(store, topic, *, by, note=""):
    """The user closes the topic's open round; `close_words` points at the
    user's words. An agent cannot close a round."""
    actor, words = _user_only(by, "closes a round")
    _check_act(words, "close")
    with write(store):
        _topic_row(store, topic)
        row = store.conn.execute(
            "SELECT * FROM discussion_rounds WHERE topic_id=? AND status='open'",
            (topic,),
        ).fetchone()
        if row is None:
            raise _conflict(f"{topic} has no open round to close")
        row = dict(row)
        words_id = record_words(store, dataclasses.replace(words, topic=topic))
        closed_by = "user-ui" if words.relayed_by == "web" else "relayed"
        store.conn.execute(
            "UPDATE discussion_rounds SET status='closed', close_note=?, closed_at=?, "
            "closed_by=?, close_words=?, version=version+1 "
            "WHERE topic_id=? AND round_no=?",
            (note or "", now_iso(), closed_by, words_id, topic, row["round_no"]),
        )
        after = dict(
            store.conn.execute(
                "SELECT * FROM discussion_rounds WHERE topic_id=? AND round_no=?",
                (topic, row["round_no"]),
            ).fetchone()
        )
        _event(
            store,
            f"{topic}#{row['round_no']}",
            "close",
            actor,
            words_id=words_id,
            before=row,
            after=after,
        )
        _old_event(
            store,
            "round",
            topic,
            "close",
            {k: v for k, v in row.items() if k != "close_words"},
            {"note": note or "", "closedBy": closed_by, "basis": None},
            words,
        )
        return after


# ---- annotation batches (spec 3.13, 4.6) ---------------------------------------------
# A batch on an Overview document is refused (`_refuse_overview_batch`):
# Overview annotations are published on save, never delivered in batches,
# and deciding/building batches for them is refused the same way.
#
# The user publishes a batch of annotations on the page with one option of
# `batch_actions` (and, for an option that needs it, the text the user typed):
# the batch's instruction, stored with the user's words. An instruction waits
# for the agent until the agent delivers what it asks for (`delivers`): a new
# version of the batch's document, a new document of its topic, or (`any`)
# either of those or records an agent made or changed since the batch was
# published (the user's own acts on records are not a delivery). A
# delivery closes it and settles the batch's open annotations; an option that
# delivers nothing (`none`) closes it on publishing, the annotations settled
# as the user's own notes. An archived annotation is never changed. A batch
# published without an instruction (by older code) after
# `meta.batch_instructions_since` is uninstructed until the user's words give
# it one (`instruct_batch`); one published before is history.

# What each `delivers` value accepts: a version, a document, records, an
# acknowledgement (a `read` batch closes when the agent says it read it).
DELIVERIES = {
    "version": ("version",),
    "document": ("document",),
    "any": ("version", "document", "records"),
    "none": (),
    "ack": ("ack",),
}
DELIVERED_KINDS = ("ruling", "decision", "question", "finding", "risk")
# A publish request (rewrite / research / note) accepts every delivery kind.
REQUEST_DELIVERIES = ("version", "document", "records", "ack")
ACTION_KEY = re.compile(r"[a-z][a-z0-9-]*")
_DELIVERY_COMMANDS = {
    "version": "doc publish <DOC> --from <file> --for-batch {batch}",
    "document": "doc new ... --for-batch {batch}",
    "records": "batch deliver {batch} --records <ID>... --note <line>",
    "ack": "batch deliver {batch} --ack --note <line>",
}
# Publishing by category has fixed delivery rules, in `annotation_store`'s
# `CATEGORY_ACTIONS`/`CATEGORY_DELIVERIES`: its instructions use reserved
# internal keys (`category:read` …), outside ACTION_KEY's alphabet, so the
# user's editable `batch_actions` rows can never take them. Renaming,
# disabling or changing what `read`, `dispatch`, `rewrite` or `record-only`
# deliver changes only the batches instructed with those rows (the legacy
# dialog path); what a category authorizes never changes.
_CATEGORY_BY_ACTION = {key: name for name, key in CATEGORY_ACTIONS.items()}
# What the page showed and the words keep, one line per category.
CATEGORY_SUMMARY = {
    "read": "Publish {count} annotation(s) for the agent to read",
    "dispatch": "Publish {count} annotation(s) as work for the agent",
    "revise": "Publish {count} annotation(s) to revise the document",
    "note": "Publish {count} annotation(s) as the user's own notes",
}


def _batch_error(code, message, remediation=None, exit_code=5):
    return ResearchError(code, message, exit_code=exit_code, remediation=remediation)


def batch_actions(store, *, include_disabled=False):
    """The options of the publish dialog, in dialog order (enabled ones only
    unless `include_disabled`). The reserved actions (the annotation
    categories, the publish request) are never options: the page publishes
    them itself."""
    reserved = ",".join("?" for _ in RESERVED_ACTION_ROWS)
    where = f" WHERE action_key NOT IN ({reserved})"
    params = [*RESERVED_ACTION_ROWS]
    if not include_disabled:
        where += " AND enabled=1"
    return [
        dict(r)
        for r in store.conn.execute(
            f"SELECT * FROM batch_actions{where} ORDER BY ordinal, action_key",
            params,
        )
    ]


def _action(store, key, *, enabled=True, editable=False):
    """The action row for `key`. `editable` is for the legacy dialog's entry
    points (`batch instruct`, the `{action, shownActions}` publish and
    `batch-actions set`): they take only the user's own options, so a reserved
    key (`category:*`, `request:send`) is unknown to them (the page publishes
    its categories and requests itself)."""
    internal = None if editable else RESERVED_ACTION_ROWS.get(key)
    if internal is not None:
        return dict(internal)
    if editable and key in RESERVED_ACTION_ROWS:
        _unknown_action(store, key)
    row = store.conn.execute(
        "SELECT * FROM batch_actions WHERE action_key=?", (key,)
    ).fetchone()
    if row is None or (enabled and not row["enabled"]):
        _unknown_action(store, key)
    return dict(row)


def _unknown_action(store, key):
    keys = [r["action_key"] for r in batch_actions(store)]
    raise _usage(
        f"{key!r} is not an option of the publish dialog",
        f"the options are {', '.join(keys)}",
        code="BATCH_ACTION_UNKNOWN",
    )


def _batch(store, batch_id):
    row = store.conn.execute(
        "SELECT * FROM review_batches WHERE batch_id=?", (batch_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no batch {batch_id}")
    return dict(row)


def _refuse_overview_batch(store, batch, action):
    """Batches do not apply to Overview docs (published on save, no agent
    delivery): publish/instruct/deliver on one is refused (CONFLICT)."""
    row = store.conn.execute(
        "SELECT doc_kind FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
    ).fetchone()
    if row is not None and row[0] in OVERVIEW_DOC_KINDS:
        raise _conflict(
            f"{action} is refused for the Overview document {batch['doc_id']} "
            f"({row[0]}); Overview annotations are published on save and are "
            "not delivered in batches",
            "answer the annotation on its document "
            "(`methodology doc show <ref> --annotations`)",
        )


def instruction_row(store, batch_id):
    """The batch's `batch_instructions` row, or None."""
    row = store.conn.execute(
        "SELECT * FROM batch_instructions WHERE batch_id=?", (batch_id,)
    ).fetchone()
    return None if row is None else dict(row)


def instructions_since(store):
    """`meta.batch_instructions_since`, or None when no code that asks for an
    instruction has opened the store yet."""
    from expnote.research.annotation_store import INSTRUCTIONS_SINCE

    return store.meta_get(INSTRUCTIONS_SINCE)


def uninstructed(store, batch):
    """Whether a batch without an instruction was published after
    `meta.batch_instructions_since` (it waits for the user's instruction),
    rather than before it (history)."""
    since = instructions_since(store)
    return (
        batch["status"] == "published"
        and since is not None
        and (batch["published_at"] or "") >= since
    )


def batch_annotations(store, batch_id):
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM annotations WHERE batch_id=? ORDER BY number", (batch_id,)
        )
    ]


def annotation_category(row):
    """A row's category; a row written before categories reads `read`."""
    return row.get("category") or DEFAULT_ANNOTATION_CATEGORY


def category_counts(rows):
    """{category: how many of these annotations carry it}, without zeros."""
    counts = {}
    for row in rows:
        name = annotation_category(row)
        counts[name] = counts.get(name, 0) + 1
    return counts


def _batch_category(action):
    """The category a category-published batch asks about, read from its
    reserved action key; None for a batch without an instruction or one
    instructed with a user option (the page shows that option's saved label)."""
    if action is None:
        return None
    return _CATEGORY_BY_ACTION.get(action["action_key"])


def _archived(store, ann_id):
    return (
        store.conn.execute(
            "SELECT 1 FROM archive_marks WHERE rec_id=?", (ann_id,)
        ).fetchone()
        is not None
    )


def _settle_batch(store, batch_id, status_by):
    """Move the batch's open annotations to settled: by the agent (its basis
    the annotation itself) on a delivery, by the user for a batch kept as
    notes. Archived annotations, and ones not open, are left as they are."""
    settled = []
    for ann in batch_annotations(store, batch_id):
        if (
            ann["visibility"] != "published"
            or ann["status"] != "open"
            or ann.get("confirmation") == "corrected"
            or _archived(store, ann["id"])
        ):
            continue
        store.status(
            ann["id"],
            expected_version=ann["version"],
            status="settled",
            status_by=status_by,
            basis=ann["id"] if status_by == "agent" else None,
        )
        settled.append(ann["id"])
    return settled


def _shown_action_label(store, words_id, key):
    """The label the option `key` had when the user picked it, read from the
    instruction's words (`shown_of`), or None when they do not show it. A
    page click shows each option as {label: key, description: its label}; a
    terminal choice shows the option the user picked, standing for the act
    `key`, under its own label."""
    if words_id is None:
        return None
    row = words(store, words_id)
    _, options = shown_of(row)
    if not isinstance(options, list):
        return None
    options = [o for o in options if isinstance(o, dict) and _filled(o.get("label"))]
    if row["kind"] == "page":
        return next(
            (
                o["description"]
                for o in options
                if o["label"] == key and _filled(o.get("description"))
            ),
            None,
        )
    if row["kind"] != "choice":
        return None
    selected = json.loads(row["selected_json"] or "[]")
    for item in selected:
        label = item.get("label") if isinstance(item, dict) else None
        for option in options:
            if (
                _filled(label)
                and _names(label, option["label"], option.get("description"))
                and _norm_label(option.get("act") or "") == _norm_label(key)
            ):
                return option["label"]
    return None


def batch_view(store, batch_id):
    """A batch and its instruction as the pages and commands show them.

    `state`: draft; history (published before the options dialog, no
    instruction); uninstructed; open (waiting for the agent); delivered;
    notes (kept as the user's notes, nothing asked of the agent). The
    option's `label` is the one the user saw when picking it, read from the
    instruction's words (`labelFrom: words`); only when the words do not show
    it (a quote) is it the option's label now (`labelFrom: table`)."""
    batch = _batch(store, batch_id)
    row = instruction_row(store, batch_id)
    action = None if row is None else _action(store, row["action_key"], enabled=False)
    if batch["status"] == "draft":
        state = "draft"
    elif row is None:
        state = "uninstructed" if uninstructed(store, batch) else "history"
    elif row["status"] == "open":
        state = "open"
    else:
        state = "notes" if action["delivers"] == "none" else "delivered"
    topic = store.conn.execute(
        "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
    ).fetchone()[0]
    shown_label = (
        None
        if row is None
        else _shown_action_label(store, row["words_id"], row["action_key"])
    )
    request = None if row is None else _request_of(row)
    view = {
        "batchId": batch_id,
        "docId": batch["doc_id"],
        "versionSeq": batch["version_seq"],
        "topic": topic,
        "publishedAt": batch["published_at"],
        "state": state,
        "category": _batch_category(action),
        "action": None
        if action is None
        else {
            "key": action["action_key"],
            "label": action["label"] if shown_label is None else shown_label,
            "labelFrom": "table" if shown_label is None else "words",
            "delivers": action["delivers"],
            "needsText": bool(action["needs_text"]),
        },
        "instruction": None if row is None else row["instruction"],
        "wordsId": None if row is None else row["words_id"],
        "delivered": None
        if row is None or row["delivered_doc"] is None
        else {"doc": row["delivered_doc"], "versionSeq": row["delivered_seq"]},
        "deliveredRecords": [] if row is None else json.loads(
            row["delivered_records_json"]
        ),
        "deliveryNote": None if row is None else row["delivery_note"],
        "closedBy": None if row is None else row["closed_by"],
        "closedAt": None if row is None else row["closed_at"],
        # The publish dialog's request ({"rewrite", "research", "note"}),
        # null for every batch instructed with an option or a category.
        "request": request,
        "annotations": [a["id"] for a in batch_annotations(store, batch_id)],
    }
    # A new selected batch (`request.perItem`) is delivered per annotation;
    # the flag is shown only while it holds, so legacy views are unchanged.
    if request is not None and request.get("perItem") is True:
        view["perItem"] = True
        view["progress"] = _batch_progress(store, batch_id)
    return view


def _request_of(row):
    """A `batch_instructions` row's stored request, or None."""
    raw = row.get("request_json") if hasattr(row, "get") else None
    if not raw:
        return None
    try:
        found = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _instruct(store, batch, action, text, words_id, actor, request=None):
    """Write the batch's instruction; an option that delivers nothing closes
    it at once and settles the batch's annotations as the user's notes. A
    `request` (the publish dialog's rewrite/research/note) is stored beside
    the instruction that carries it."""
    batch_id = batch["batch_id"]
    at = now_iso()
    store.conn.execute(
        "INSERT INTO batch_instructions(batch_id, action_key, instruction, words_id, "
        "request_json, created_at) VALUES(?,?,?,?,?,?)",
        (
            batch_id,
            action["action_key"],
            text,
            words_id,
            None if request is None else _json(request),
            at,
        ),
    )
    _event(
        store,
        batch_id,
        "instruct",
        actor,
        words_id=words_id,
        after=instruction_row(store, batch_id),
    )
    settled = []
    if action["delivers"] == "none":
        settled = _settle_batch(store, batch_id, "user")
        store.conn.execute(
            "UPDATE batch_instructions SET status='closed', closed_by='system', "
            "closed_at=? WHERE batch_id=?",
            (at, batch_id),
        )
        _event(
            store,
            batch_id,
            "close",
            "system",
            after={**instruction_row(store, batch_id), "settled": settled},
        )
    return settled


def _page_instruction(action, instruction):
    """The text the user typed in the dialog, verbatim: required for an
    option that needs text, refused for one that takes none."""
    if action["needs_text"]:
        if not _filled(instruction):
            raise _usage(
                f"{action['label']!r} needs the instruction written in the dialog",
                "write the instruction, or pick another option",
                code="BATCH_INSTRUCTION_REQUIRED",
            )
        return instruction
    if _filled(instruction):
        raise _usage(
            f"{action['label']!r} takes no written instruction",
            "pick the option that takes an instruction, or leave the text empty",
        )
    return ""


def publish_batch(store, batch_id, *, expected_version, action, instruction=None,
                  shown=None):  # fmt: skip
    """The user publishes a draft batch on the page with the option picked in
    the publish dialog (`action`, a key of `batch_actions`) and, for an
    option that needs it, the instruction typed there. `shown` lists the
    options the dialog showed, each {key, label, needsText}; it is required
    (`BATCH_SHOWN_REQUIRED`) and must equal the options enabled now, item by
    item (`BATCH_ACTIONS_CHANGED` otherwise). The click is stored as
    `user_words(kind='page')`: the key selected, the options shown, the typed
    text as its quote. No choice is `BATCH_ACTION_REQUIRED`.

    Returns the batch's view and the annotations settled (an option that
    delivers nothing)."""
    if not _filled(action):
        raise _usage(
            "a batch is published with one of the dialog's options",
            "pick what the agent is to do with these annotations",
            code="BATCH_ACTION_REQUIRED",
        )
    if shown is None:
        raise _usage(
            "the options the dialog showed are required",
            "send shownActions: [{key, label, needsText}, ...] with the choice",
            code="BATCH_SHOWN_REQUIRED",
        )
    with write(store):
        batch = _batch(store, batch_id)
        _refuse_overview_batch(store, batch, "publishing a batch")
        if batch["status"] != "draft":
            raise _conflict(f"{batch_id} is already published")
        row = _action(store, action, editable=True)
        options = batch_actions(store)
        if [(o["key"], o["label"], o["needsText"]) for o in shown] != [
            (o["action_key"], o["label"], bool(o["needs_text"])) for o in options
        ]:
            raise _conflict(
                "the dialog's options changed since the page was loaded",
                "reload the page and choose again",
                code="BATCH_ACTIONS_CHANGED",
            )
        text = _page_instruction(row, instruction)
        topic = store.conn.execute(
            "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
        ).fetchone()[0]
        # Built directly rather than with `clicked`, which trims the text: the
        # instruction is kept as the user typed it.
        words = Words(
            "page",
            "web",
            quote=text or None,
            selected=(row["action_key"],),
            shown=tuple(
                {"label": o["key"], "description": o["label"]} for o in shown
            ),
            topic=topic,
        )
        words_id = record_words(store, words)
        store.publish_batch(batch_id, expected_version=expected_version)
        settled = _instruct(store, _batch(store, batch_id), row, text, words_id, "web")
        return {"batch": batch_view(store, batch_id), "settled": settled}


def _split_batch(store, batch, ann_ids):
    """A new draft batch on the same version for `ann_ids`, which move into
    it; the caller publishes it. `batch` is the row the annotations leave."""
    at = now_iso()
    row = dict(
        batch_id=store.next_batch_id(),
        doc_id=batch["doc_id"],
        version_seq=batch["version_seq"],
        version_sha256=batch["version_sha256"],
        status="draft",
        author_id=batch["author_id"],
        summary_note=batch["summary_note"],
        created_at=at,
        published_at=None,
        version=1,
    )
    store.insert("review_batches", row)
    marks = ",".join("?" for _ in ann_ids)
    store.conn.execute(
        f"UPDATE annotations SET batch_id=? WHERE id IN ({marks})",
        (row["batch_id"], *ann_ids),
    )
    _event(store, row["batch_id"], "create", "web", after=row)
    return row


def publish_by_category(store, batch_id, *, expected_version, counts):
    """The page publishes a draft batch by category: `counts` is what the page
    shows, {category: how many of the batch's drafts it has}, and it must
    equal the batch's own counts (`BATCH_DRAFTS_CHANGED`, exit 5, when a draft
    was added, deleted or recategorised since the page was loaded).

    The drafts are split into one published batch per category present, each
    instructed with the option of `CATEGORY_ACTIONS` and no written text (the
    annotations themselves are what is asked), so `revise` asks for a new
    version, `dispatch` for work in the agent's hands, `note` closes at once as
    the user's own notes, and `read` stays open until the agent acknowledges
    it. The click is stored as the user's words (`kind='page'`), one per
    batch, with the page's own summary of what it asked. Returns
    {batches: [batch_view...], settled: [ids]}."""
    from expnote.research.annotation_store import ANNOTATION_CATEGORIES

    if not isinstance(counts, dict):
        raise _usage(
            "publishing by category needs counts: {category: how many}",
            "send counts: {\"read\": 2, \"revise\": 1} from the page",
            code="BATCH_COUNTS_REQUIRED",
        )
    for name, value in counts.items():
        if name not in ANNOTATION_CATEGORIES:
            from expnote.research.annotation_store import check_annotation_category

            check_annotation_category(name)  # raises ANNOTATION_CATEGORY_UNKNOWN
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise _usage(
                f"counts[{name!r}] is how many of the batch's drafts it has"
            )
    with write(store):
        batch = _batch(store, batch_id)
        _refuse_overview_batch(store, batch, "publishing a batch")
        if batch["status"] != "draft":
            raise _conflict(f"{batch_id} is already published")
        rows = batch_annotations(store, batch_id)
        actual = category_counts(rows)
        shown = {name: int(n) for name, n in counts.items() if n}
        # Counts first: a draft added, deleted or recategorised after the page
        # loaded changes the version too, but BATCH_DRAFTS_CHANGED is what the
        # page understands (an edit that leaves the counts unchanged is a
        # version CONFLICT below).
        if not rows:
            raise _batch_error(
                "BATCH_DRAFTS_CHANGED",
                f"{batch_id} holds no drafts to publish by category",
                "write the user's annotations on the page and publish again",
            )
        if shown != actual:
            raise _batch_error(
                "BATCH_DRAFTS_CHANGED",
                f"the page shows {_counts_text(shown)}; {batch_id} holds "
                f"{_counts_text(actual)}",
                "reload the page and publish again",
            )
        store._check(batch, expected_version)
        topic = store.conn.execute(
            "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
        ).fetchone()[0]
        card = ", ".join(
            f"{count} {name}" for name, count in sorted(actual.items())
        )
        # Every category's drafts move to their own batch first (the first
        # category present keeps this one), so no published annotation is
        # republished when its own batch is published.
        order = [name for name in ANNOTATION_CATEGORIES if name in actual]
        targets = {}
        for category in order:
            if category == order[0]:
                targets[category] = batch
                continue
            ids = [r["id"] for r in rows if annotation_category(r) == category]
            targets[category] = _split_batch(store, batch, ids)
        settled = []
        for category in order:
            key = CATEGORY_ACTIONS[category]
            action = _action(store, key, enabled=False)
            summary = CATEGORY_SUMMARY[category].format(count=actual[category])
            target = targets[category]
            words = page_words(
                [key],
                shown=[{"label": key, "description": summary}],
                description=f"Publish {card} (by category)",
                topic=topic,
            )
            words_id = record_words(store, words)
            store.publish_batch(target["batch_id"], expected_version=target["version"])
            settled += _instruct(
                store, _batch(store, target["batch_id"]), action, "", words_id, "web"
            )
        return {
            "batches": [batch_view(store, targets[c]["batch_id"]) for c in order],
            "settled": settled,
        }


def _counts_text(counts):
    return ", ".join(f"{n} {name}" for name, n in sorted(counts.items())) or "none"


def _plural(count, word):
    return f"{count} {word}" + ("" if count == 1 else "s")


REQUEST_KEYS = ("rewrite", "research", "note")


def check_request(value):
    """The publish dialog's request: {rewrite: bool, research: bool, note: str}.
    A missing flag is false and a missing note is empty, so a page that sends
    only what it changed still publishes what the user chose."""
    if not isinstance(value, dict):
        raise _usage(
            "a publish request is {rewrite, research, note}",
            'send request: {"rewrite": true, "research": false, "note": ""}',
            code="BATCH_REQUEST_REQUIRED",
        )
    unknown = sorted(set(value) - set(REQUEST_KEYS))
    if unknown:
        raise _usage(
            f"a publish request has rewrite, research and note, not {unknown[0]!r}"
        )
    checked = {}
    for key in ("rewrite", "research"):
        flag = value.get(key, False)
        if not isinstance(flag, bool):
            raise _usage(f"request[{key!r}] is true or false")
        checked[key] = flag
    note = value.get("note", "")
    if note is None:
        note = ""
    if not isinstance(note, str):
        raise _usage("request['note'] is the user's note, as text")
    checked["note"] = note.strip()
    return checked


def request_summary(request):
    """What a request asks, in a few words: `rewrite + research`, or `read
    only` when neither box was ticked."""
    asked = [name for name in ("rewrite", "research") if request.get(name)]
    return " + ".join(asked) or "read only"


SELECTION_KEYS = ("id", "expectedVersion", "body", "intent", "category")


def _check_selection(selection):
    """The shape of a publish selection (workflow v2 B): a nonempty list of
    {id, expectedVersion, body?, intent?, category?}, no id twice. An
    explicit empty list is refused here (`BATCH_SELECTION_EMPTY`): it must
    never fall back to publishing the whole batch. `intent: None` clears an
    intent; an absent `category` keeps the draft's. Membership in the batch
    and each item's version are checked inside the publish transaction."""
    if not isinstance(selection, list):
        raise _usage(
            "a selection is a list of {id, expectedVersion, body, intent, category}",
            'send selection: [{"id": "ANN-...", "expectedVersion": 2}]',
        )
    if not selection:
        raise _usage(
            "the selection is empty; nothing is published",
            "tick at least one annotation, or publish without a selection "
            "to send the whole batch",
            code="BATCH_SELECTION_EMPTY",
        )
    items = []
    seen = set()
    for raw in selection:
        if not isinstance(raw, dict):
            raise _usage("a selection item is {id, expectedVersion, ...}")
        unknown = sorted(set(raw) - set(SELECTION_KEYS))
        if unknown:
            raise _usage(
                "a selection item has id, expectedVersion, body, intent and "
                f"category, not {unknown[0]!r}"
            )
        ident = raw.get("id")
        if not isinstance(ident, str) or not ident:
            raise _usage("a selection item needs the annotation's id")
        if ident in seen:
            raise _usage(
                f"{ident} is selected twice",
                "select each annotation once",
                code="BATCH_SELECTION_DUPLICATE",
            )
        seen.add(ident)
        version = raw.get("expectedVersion")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise _usage(
                f"{ident}'s expectedVersion is the annotation version the "
                "page read",
                "reload the page and select again",
                code="USAGE_MISSING_OPTION",
            )
        item = {"id": ident, "expectedVersion": version}
        if "body" in raw:
            if not isinstance(raw["body"], str) or not raw["body"].strip():
                raise _usage(f"{ident}'s selected body is nonempty text")
            item["body"] = raw["body"]
        if "intent" in raw:
            item["intent"] = check_annotation_intent(raw["intent"])
        if "category" in raw and raw["category"] is not None:
            item["category"] = check_annotation_category(raw["category"])
        items.append(item)
    return items


def publish_request(  # fmt: skip
    store, batch_id, *, expected_version, request, counts, selection=None
):
    """The page publishes a draft batch with the publish request: `counts` is
    what the page shows, {send, notes} -- `send` being the drafts whose
    category is not `note` -- and it must equal the batch's own counts
    (`BATCH_DRAFTS_CHANGED`, exit 5, when a draft was added, deleted or
    recategorised since the page was loaded).

    The `send` drafts form ONE published batch, instructed with the reserved
    `request:send` action and the request itself
    (`batch_instructions.request_json`),
    so any delivery closes it: a new version (`rewrite`), a new document
    (`research`), records, or an acknowledgement. The `note` drafts, if any,
    form a batch of their own, closed at once as the user's own notes. Each
    click is stored as the user's words (`kind='page'`) with the page's own
    summary of what it asked. Returns {batches: [batch_view...], settled: [ids]}.

    `selection` (workflow v2 B) is optional: omitted, the whole batch
    publishes as above. Given, only the selected drafts publish -- the
    `send` ones as one `request:send` batch stored with `perItem: true` in
    its request, the `note` ones (category after any per-item edit) as
    their own notes batch -- and the unselected drafts stay in this draft
    batch, its version bumped by the split. An explicit empty selection is
    refused. Each item's `body`/`intent`/`category` edit is applied in the
    same transaction (the whole publish rolls back on any conflict), and
    `counts` then counts the SELECTION after those edits (`send` selected
    non-notes, `notes` selected notes). When drafts remain, the result also
    carries `remaining`:
    this batch's view, with the version the next publish must expect.
    """
    request = check_request(request)
    if not isinstance(counts, dict):
        raise _usage(
            "publishing with a request needs counts: {send, notes}",
            'send counts: {"send": 3, "notes": 1} from the page',
            code="BATCH_COUNTS_REQUIRED",
        )
    shown = {}
    for name in ("send", "notes"):
        value = counts.get(name, 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise _usage(f"counts[{name!r}] is how many of the batch's drafts it has")
        shown[name] = value
    unknown = sorted(set(counts) - {"send", "notes"})
    if unknown:
        raise _usage(f"counts counts send and notes, not {unknown[0]!r}")
    items = None if selection is None else _check_selection(selection)
    with write(store):
        batch = _batch(store, batch_id)
        _refuse_overview_batch(store, batch, "publishing a batch")
        if batch["status"] != "draft":
            raise _conflict(f"{batch_id} is already published")
        rows = batch_annotations(store, batch_id)
        by_id = {r["id"]: r for r in rows}
        items_by_id = {}
        if items is not None:
            items_by_id = {item["id"]: item for item in items}
            changed = [
                ident for ident, item in items_by_id.items()
                if ident not in by_id
                or by_id[ident]["version"] != item["expectedVersion"]
            ]
            if changed:
                raise ResearchError(
                    "BATCH_SELECTION_CHANGED",
                    f"Drafts changed in {batch_id}: {', '.join(changed)}",
                    exit_code=5, details={"changed": changed},
                    remediation="reload the page and review the changed drafts",
                )

        def effective_category(row):
            item = items_by_id.get(row["id"])
            if item is not None and "category" in item:
                return item["category"]
            return annotation_category(row)

        if items is None:
            chosen = rows
        else:
            chosen = [r for r in rows if r["id"] in items_by_id]
        send_ids = [
            r["id"] for r in chosen if effective_category(r) != "note"
        ]
        note_ids = [r["id"] for r in chosen if effective_category(r) == "note"]
        actual = {"send": len(send_ids), "notes": len(note_ids)}
        # Counts first: a draft added, deleted or recategorised after the page
        # loaded changes the version too, but BATCH_DRAFTS_CHANGED is what the
        # page understands.
        if not rows:
            raise _batch_error(
                "BATCH_DRAFTS_CHANGED",
                f"{batch_id} holds no drafts to publish",
                "write the user's annotations on the page and publish again",
            )
        if shown != actual:
            raise _batch_error(
                "BATCH_DRAFTS_CHANGED",
                f"the page shows {_counts_text(shown)}; {batch_id} holds "
                f"{_counts_text(actual)}",
                "reload the page and publish again",
            )
        # A request asks the agent to do something with the annotations it
        # sends; with only notes there is nobody to ask.
        if not actual["send"] and (
            request["rewrite"] or request["research"] or request["note"]
        ):
            raise _usage(
                "nothing is sent to the agent; the request needs at least one "
                "annotation to send",
                "untick rewrite and research and clear the note, or publish "
                "an annotation whose category is not note",
            )
        store._check(batch, expected_version)
        if items is not None:
            # Every selected item at the version the page read, then its
            # dialog edits -- all in this transaction, so a conflict rolls
            # the whole publish (and every edit with it) back.
            for item in items:
                row = by_id[item["id"]]
                new_body = item.get("body", row["body"])
                new_intent = (
                    item["intent"] if "intent" in item else row.get("intent")
                )
                new_category = item.get("category", annotation_category(row))
                if new_category == "note":
                    new_intent = None
                if (
                    new_body == row["body"]
                    and new_intent == row.get("intent")
                    and new_category == annotation_category(row)
                ):
                    continue
                if row["visibility"] == "published" and store.conn.execute(
                    "SELECT 1 FROM annotation_replies WHERE annotation_id=?",
                    (item["id"],),
                ).fetchone():
                    raise ResearchError(
                        "ANNOTATION_LOCKED",
                        f"{item['id']} has replies and can no longer be changed",
                        exit_code=5,
                        remediation="reload the page; hand it over as it is",
                    )
                store.conn.execute(
                    "UPDATE annotations SET body=?,intent=?,category=?,"
                    "updated_at=?,version=version+1 WHERE id=?",
                    (new_body, new_intent, new_category, now_iso(), item["id"]),
                )
                store.event(
                    "annotation",
                    item["id"],
                    "edit-draft" if row["visibility"] == "draft" else "edit",
                    row,
                    store.get("annotations", item["id"]),
                )
        topic = store.conn.execute(
            "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
        ).fetchone()[0]
        # Each group publishes as its own batch. When nothing is left
        # behind the first group keeps this batch row (the old behaviour:
        # the send drafts, or the notes when only notes publish); with a
        # selection that leaves drafts behind, every selected group splits
        # off and those drafts stay in this batch.
        unselected = [
            r["id"] for r in rows if r["id"] not in items_by_id
        ] if items is not None else []
        groups = []
        if send_ids:
            groups.append(("send", send_ids))
        if note_ids:
            groups.append(("note", note_ids))
        targets = {}
        for index, (name, ids) in enumerate(groups):
            if index == 0 and not unselected:
                targets[name] = batch
            else:
                targets[name] = _split_batch(store, batch, ids)
        if unselected:
            store.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (batch_id,),
            )
        settled = []
        asked = []
        if send_ids:
            summary = request_summary(request)
            description = (
                f"Publish {_plural(actual['send'], 'annotation')}: {summary}"
            )
            if request["note"]:
                description += f"; note: {request['note']}"
            words = page_words(
                [REQUEST_ACTION],
                shown=[{"label": REQUEST_ACTION, "description": summary}],
                description=description,
                topic=topic,
            )
            words_id = record_words(store, words)
            target_id = targets["send"]["batch_id"]
            store.publish_batch(
                target_id, expected_version=_batch(store, target_id)["version"]
            )
            stored_request = (
                {**request, "perItem": True} if items is not None else request
            )
            settled += _instruct(
                store,
                _batch(store, target_id),
                _action(store, REQUEST_ACTION, enabled=False),
                "",
                words_id,
                "web",
                request=stored_request,
            )
            asked.append(target_id)
        if note_ids:
            key = CATEGORY_ACTIONS["note"]
            summary = CATEGORY_SUMMARY["note"].format(count=actual["notes"])
            words = page_words(
                [key],
                shown=[{"label": key, "description": summary}],
                description=(
                    f"Publish {_plural(actual['notes'], 'annotation')}: "
                    "the user's notes"
                ),
                topic=topic,
            )
            words_id = record_words(store, words)
            target_id = targets["note"]["batch_id"]
            store.publish_batch(
                target_id, expected_version=_batch(store, target_id)["version"]
            )
            settled += _instruct(
                store,
                _batch(store, target_id),
                _action(store, key, enabled=False),
                "",
                words_id,
                "web",
            )
            asked.append(target_id)
        result = {
            "batches": [batch_view(store, b) for b in asked],
            "settled": settled,
        }
        if unselected:
            result["remaining"] = batch_view(store, batch_id)
            result["remaining"]["version"] = _batch(store, batch_id)["version"]
        return result


def review_complete(
    store, doc_id, *, version_seq, request, counts, selection
):
    """The user's "Review complete" on one document version: hand over the
    selected saved annotations (and legacy drafts) as one publish request.

    The selected rows move into a draft batch of the version (a legacy one is
    reused; unselected legacy drafts stay in it) which `publish_request` then
    publishes, so the batch, its instruction and its delivery are exactly those
    of the publish dialog. Unselected saved annotations stay as they are.
    Selected rows must be pending on this version (`BATCH_SELECTION_CHANGED`
    otherwise); the whole write rolls back on any conflict."""
    from expnote.research.annotation_store import review_pending

    items = _check_selection(selection)
    with write(store):
        doc = store.get("discussion_docs", doc_id)
        doc_id = doc["doc_id"]
        if not doc.get("topic_id"):
            raise _conflict("review batches are not available for this document")
        draft_batches = [
            b["batch_id"]
            for b in store.rows("review_batches")
            if b["doc_id"] == doc_id
            and b["version_seq"] == version_seq
            and b["status"] == "draft"
        ]
        eligible = {
            a["id"]: a
            for a in store.rows("annotations")
            if a["doc_id"] == doc_id
            and a["version_seq"] == version_seq
            and (
                (review_pending(a) and not _archived(store, a["id"]))
                or (a["visibility"] == "draft" and a["batch_id"] in draft_batches)
            )
        }
        missing = [i["id"] for i in items if i["id"] not in eligible]
        if missing:
            raise ResearchError(
                "BATCH_SELECTION_CHANGED",
                f"no longer waiting to be sent: {', '.join(missing)}",
                exit_code=5,
                details={"changed": missing},
                remediation="reload the page and review the changed annotations",
            )
        chosen = [eligible[i["id"]] for i in items]
        holding = [a["batch_id"] for a in chosen if a["batch_id"]]
        if holding or draft_batches:
            target = (holding or draft_batches)[0]
        else:
            target = store.create_batch(
                doc_id,
                expected_version=chosen[0]["version_sha256"],
                author_id="user",
                version_seq=version_seq,
            )["batch_id"]
        moved = [a for a in chosen if a["batch_id"] != target]
        for ann in moved:
            store.conn.execute(
                "UPDATE annotations SET batch_id=? WHERE id=?", (target, ann["id"])
            )
        for batch_id in {a["batch_id"] for a in moved if a["batch_id"]}:
            store.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (batch_id,),
            )
        return publish_request(
            store,
            target,
            expected_version=_batch(store, target)["version"],
            request=request,
            counts=counts,
            selection=selection,
        )


def _same_version_text(store, ann, sha) -> bool:
    """Whether `sha` is a text of the annotation's version: its own, or one of
    its amendments (the page of an amended version sends the text it shows)."""
    if sha == ann.get("version_sha256"):
        return True
    from expnote.research.annotation_store import revision_shas

    return bool(ann.get("doc_id")) and sha in revision_shas(
        store.conn, ann["doc_id"], ann.get("version_seq")
    ).values()


def send_draft_now(
    store,
    ann_id,
    *,
    expected_version,
    expected_batch_version=None,
    expected_sha256,
    body=None,
    intent="question",
    anchor=None,
):
    """Send one existing draft to the agent at once, as an `ask` (workflow
    v2 A): the draft keeps its id, anchor and number, leaves its draft
    batch (the batch version moves; an emptied batch is removed), and
    becomes a published, open ask carrying `intent` (only `question` --
    a revision or research sent at once goes as a one-item publish
    request, not an ask). `expected_version` is the annotation's,
    `expected_batch_version` its draft batch's and `expected_sha256` the
    document version the draft was written on; any mismatch is a conflict
    and nothing is written, so a retried submit never delivers twice
    (the second attempt finds the annotation published, at a new version).
    A `body` replaces the draft's text (the edited wording); an `anchor`
    (a dict, its `source` already resolved by the caller) replaces its
    anchor. A note (`category='note'`) is never sent this way: recategorise
    it explicitly first. Returns the annotation row.
    """
    intent = check_annotation_intent(intent) or "question"
    if intent != "question":
        raise _usage(
            f"sending a draft now asks a question, not intent {intent!r}",
            "send it as a one-item publish selection with that intent, or "
            "choose intent 'question' here",
        )
    if body is not None and (not isinstance(body, str) or not body.strip()):
        raise _usage("send-now body is the question's nonempty text")
    if anchor is not None and not isinstance(anchor, dict):
        raise _usage("send-now anchor is an object")
    with write(store):
        ann = store.get("annotations", ann_id)
        store._check(ann, expected_version)
        if ann["visibility"] != "draft":
            raise _conflict(
                f"{ann_id} is already published; only a draft can be sent now"
            )
        if ann.get("intent") in ("revision", "research"):
            raise _conflict("Publish this request or change its intent first")
        if annotation_category(ann) == "note":
            raise _conflict(
                f"{ann_id} is a note; a note is never sent to the agent",
                "change its category to a sendable one first, then send it",
            )
        if not _same_version_text(store, ann, expected_sha256):
            raise _conflict(
                "the document version this draft was written on has changed",
                "reload the page and send again",
            )
        batch = None
        batch_id = ann.get("batch_id")
        if batch_id:
            batch = _batch(store, batch_id)
            _refuse_overview_batch(store, batch, "sending a draft now")
            if batch["status"] != "draft":
                raise _conflict(f"{batch_id} is already published")
            if expected_batch_version is None:
                raise _usage(
                    "sending a draft now needs expectedBatchVersion",
                    "send the draft batch's version with the request",
                    code="USAGE_MISSING_OPTION",
                )
            store._check(batch, expected_batch_version)
            if (batch["doc_id"], batch["version_seq"], batch["version_sha256"]) != (
                ann.get("doc_id"),
                ann.get("version_seq"),
                ann.get("version_sha256"),
            ):
                raise _conflict("the draft's batch is not on its document version")
        at = now_iso()
        store.conn.execute(
            "UPDATE annotations SET visibility='published',status='open',ask=1,"
            "category='read',"
            "intent=?,body=?,anchor_json=COALESCE(?,anchor_json),batch_id=NULL,"
            "user_rev=?,published_at=?,updated_at=?,version=version+1 WHERE id=?",
            (
                intent,
                ann["body"] if body is None else body,
                None if anchor is None else _json(anchor),
                store.next_user_rev(),
                at,
                at,
                ann_id,
            ),
        )
        new = store.get("annotations", ann_id)
        store.event("annotation", ann_id, "send-now", ann, new)
        if batch is not None:
            remaining = store.conn.execute(
                "SELECT COUNT(*) FROM annotations WHERE batch_id=?", (batch_id,)
            ).fetchone()[0]
            if remaining:
                store.conn.execute(
                    "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                    (batch_id,),
                )
            else:
                number = batch_id.removeprefix("BAT-")
                if number.isdigit():
                    store._seed_counter("batch", int(number) + 1)
                store.event(
                    "batch", batch_id, "send-now", batch, {"deleted": True}
                )
                store.conn.execute(
                    "DELETE FROM review_batches WHERE batch_id=?", (batch_id,)
                )
        return new


# ---- recalling a sent ask ----------------------------------------------------
#
# A sent Ask may be taken back while nothing has happened to it: published,
# independent (in no batch), ui-origin and user-authored, still open, with
# no reply, outcome (delivery), link, archive mark or record reference, and
# not on an Overview document. `recall_ask` returns it to an ordinary
# feedback draft on its original document version — same id, number, scope,
# anchor and body — in a draft batch on that version (an existing one
# reused, its version moved; otherwise a new one). Schema v20 backs the
# same conditions in the three published-annotation triggers, keyed to
# the `recall-ask` event written first in the same transaction, so no
# other published rewrite goes through.


def recallable_ask_ids(store, doc_id):
    """One read for all open Asks on the page, using the trigger predicate."""
    return {
        row[0]
        for row in store.conn.execute(
            "SELECT OLD.id FROM annotations AS OLD WHERE OLD.doc_id=? AND "
            + RECALLABLE_ASK_SQL,
            (doc_id,),
        )
    }


def can_recall_ask(store, ann):
    """Recheck the stored row under the write lock before a recall."""
    if ann is None or "id" not in ann.keys():
        return False
    return store.conn.execute(
        "SELECT 1 FROM annotations AS OLD WHERE OLD.id=? AND " + RECALLABLE_ASK_SQL,
        (ann["id"],),
    ).fetchone() is not None


def _restored_intent(store, ann_id):
    """The intent a recalled ask drafts with again: the one it carried
    into its most recent `send-now` (from that event's before row), or
    `comment` — an ordinary feedback draft — when it has none."""
    row = store.conn.execute(
        "SELECT before FROM annotation_events WHERE entity_type='annotation'"
        " AND entity_id=? AND action='send-now' ORDER BY seq DESC LIMIT 1",
        (ann_id,),
    ).fetchone()
    if row is None or not row[0]:
        return "comment"
    try:
        before = json.loads(row[0])
    except (TypeError, ValueError):
        return "comment"
    intent = before.get("intent") if isinstance(before, dict) else None
    return intent if intent in ANNOTATION_INTENTS else "comment"


def recall_ask(store, ann_id, *, expected_version, expected_sha256):
    """Take a sent ask back to an ordinary feedback draft.

    Only an ask `can_recall_ask` accepts may be recalled: published,
    independent, ui-origin, user-authored and open, on a document
    version, with no reply, delivery, link, archive or record
    reference, and not on an Overview document. The annotation keeps
    its id, number, scope, document version, anchor and body; it
    becomes a draft (`ask` cleared, no longer published) carrying the
    intent it had before its most recent `send-now`, or `comment` when
    it has none, in a draft batch on its own version — an existing
    draft batch there is reused (its version moves), otherwise a new
    one is created. `expected_version` is the annotation's and
    `expected_sha256` the document version it was sent on; any
    mismatch, and any blocker, is a conflict and nothing is written,
    so a retried recall never creates a second draft or batch. The
    `recall-ask` event is written first, in the same transaction, and
    binds the before/after rows the schema's recall exception
    requires. Returns the updated annotation row.
    """
    with write(store):
        ann = store.get("annotations", ann_id)
        store._check(ann, expected_version)
        if not _same_version_text(store, ann, expected_sha256):
            raise _conflict(
                "the document version this ask was sent on has changed",
                "reload the page and review the ask again",
            )
        if not can_recall_ask(store, ann):
            raise _conflict(
                f"{ann_id} is no longer eligible for recall",
                "refresh and check for replies, deliveries or linked records",
            )
        row = store.conn.execute(
            "SELECT * FROM review_batches WHERE doc_id=? AND version_seq=?"
            " AND version_sha256=? AND status='draft' ORDER BY batch_id LIMIT 1",
            (ann["doc_id"], ann["version_seq"], ann["version_sha256"]),
        ).fetchone()
        created = row is None
        if created:
            batch = store.create_batch(
                ann["doc_id"],
                expected_version=ann["version_sha256"],
                author_id=ann["author_id"],
                version_seq=ann["version_seq"],
            )
        else:
            batch = dict(row)
        at = now_iso()
        intent = _restored_intent(store, ann_id)
        new_rev = store.next_user_rev()
        predicted = {
            **ann,
            "visibility": "draft",
            "status": "draft",
            "ask": 0,
            "intent": intent,
            "batch_id": batch["batch_id"],
            "user_rev": new_rev,
            "published_at": None,
            "updated_at": at,
            "version": ann["version"] + 1,
        }
        # The binding event goes first: the triggers admit the recall
        # only while this event, naming the row's own before/after
        # versions and batch, is present in the same transaction.
        # A reader may have acknowledged the question without answering.
        # Its old cursor is obsolete and must not pin a deletable draft.
        store.conn.execute(
            "DELETE FROM reader_cursors WHERE annotation_id=?", (ann_id,)
        )
        store.event("annotation", ann_id, "recall-ask", ann, predicted)
        store.conn.execute(
            "UPDATE annotations SET visibility='draft',status='draft',ask=0,"
            "intent=?,batch_id=?,user_rev=?,published_at=NULL,updated_at=?,"
            "version=version+1 WHERE id=?",
            (intent, batch["batch_id"], new_rev, at, ann_id),
        )
        if not created:
            store.conn.execute(
                "UPDATE review_batches SET version=version+1 WHERE batch_id=?",
                (batch["batch_id"],),
            )
        return store.get("annotations", ann_id)


def _relayed_instruction(action, words, instruction):
    """The instruction of a batch the user instructs in the terminal: for an
    option that needs text, the user's sentence (a quote), or with a choice
    `instruction`, which is the whole description the picked option showed
    (its label or the action key is the option's name, not an instruction);
    an option that takes no text takes none."""
    if not action["needs_text"]:
        if _filled(instruction):
            raise _usage(
                f"{action['action_key']} takes no instruction text",
                "leave --instruction out",
            )
        return ""
    if words.kind == "quote":
        if instruction is not None and instruction.strip() != words.quote.strip():
            raise _words_required(
                "the instruction is the user's own text, and it differs from the "
                "quote",
                "give the user's sentence with --quote and leave --instruction out",
            )
        return words.quote
    if not _filled(instruction):
        raise _words_required(
            f"{action['action_key']} needs the user's instruction",
            "relay the sentence the user wrote with --quote, or pass --instruction "
            "with the text of the option the user picked",
        )
    options = [words.shown_option(item) for item in words.selected]
    names = {action["action_key"]} | {str(o.get("label") or "") for o in options}
    wanted = _one_line(instruction)
    if wanted.casefold() in {_one_line(name).casefold() for name in names if name}:
        raise _choice_mismatch(
            "the instruction is the name of the option the user picked (its "
            "label or action key), not an instruction it showed",
            "pass the whole description the option showed, or relay the "
            "user's own sentence with --quote",
            code="CHOICE_TEXT_MISMATCH",
        )
    texts = [str(o.get("description") or "") for o in options]
    if not any(texts):
        raise _choice_mismatch(
            "the option the user picked showed no description, so the dialog "
            "showed no instruction to relay with --instruction",
            "relay the sentence the user wrote with --quote",
            code="CHOICE_TEXT_MISMATCH",
        )
    for text in texts:
        if text and wanted == _one_line(text):
            return text
    raise _choice_mismatch(
        "the instruction is not the whole description of the option the user "
        "picked",
        code="CHOICE_TEXT_MISMATCH",
    )


def instruct_batch(store, batch_id, action, *, by, instruction=None):
    """The user's instruction for a batch published without one after
    `meta.batch_instructions_since` (`batch instruct`), on the user's words:
    a quote, or a terminal choice whose picked option stands for the act
    `action` and whose dialog names the batch. A batch published before is
    history (`BATCH_HISTORICAL`); one with an instruction keeps it."""
    actor, words = _user_only(by, "says what the agent is to do with a batch")
    if words.kind == "page":
        raise _usage("a page click instructs a batch only by publishing it")
    with write(store):
        batch = _batch(store, batch_id)
        _refuse_overview_batch(store, batch, "instructing a batch")
        if batch["status"] != "published":
            raise _conflict(
                f"{batch_id} is a draft; the user publishes it on the page",
                code="BATCH_NOT_PUBLISHED",
            )
        if instruction_row(store, batch_id) is not None:
            raise _conflict(
                f"{batch_id} already has the user's instruction",
                f"methodology show {batch_id} shows it",
                code="BATCH_INSTRUCTED",
            )
        if not uninstructed(store, batch):
            raise _conflict(
                f"{batch_id} was published before the options dialog; its "
                "annotations are history",
                "the user comments on the current version to ask for more",
                code="BATCH_HISTORICAL",
            )
        row = _action(store, action, editable=True)
        _check_act(words, row["action_key"])
        _check_target(words, batch_id)
        text = _relayed_instruction(row, words, instruction)
        topic = store.conn.execute(
            "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
        ).fetchone()[0]
        words_id = record_words(store, dataclasses.replace(words, topic=topic))
        settled = _instruct(store, batch, row, text, words_id, actor)
        return {"batch": batch_view(store, batch_id), "settled": settled}


def open_instruction(store, batch_id, kind):
    """The batch's open instruction, if a delivery of `kind` (version,
    document, records) is what it asks for; otherwise a coded refusal:
    BATCH_UNINSTRUCTED, BATCH_CLOSED, BATCH_DELIVERY_MISMATCH (exit 5)."""
    batch = _batch(store, batch_id)
    _refuse_overview_batch(store, batch, "delivering a batch")
    row = instruction_row(store, batch_id)
    if row is None:
        if batch["status"] == "published" and uninstructed(store, batch):
            raise _batch_error(
                "BATCH_UNINSTRUCTED",
                f"{batch_id} has no instruction yet",
                "ask the user what to do with it and record the answer: "
                f"methodology batch instruct {batch_id} --action <key> "
                "(--quote|--choice)",
            )
        if batch["status"] == "draft":
            raise _batch_error(
                "BATCH_NOT_PUBLISHED",
                f"{batch_id} is a draft; there is nothing to deliver",
            )
        raise _batch_error(
            "BATCH_HISTORICAL",
            f"{batch_id} was published before the options dialog; it asks for "
            "no delivery",
        )
    if row["status"] != "open":
        raise _batch_error(
            "BATCH_CLOSED", f"{batch_id} is closed; there is nothing to deliver"
        )
    action = _action(store, row["action_key"], enabled=False)
    # A request asks for what its boxes said, but any delivery closes it: a
    # version, a new document, records, or the agent's word that it read them.
    wanted = (
        REQUEST_DELIVERIES
        if action["action_key"] == REQUEST_ACTION
        else DELIVERIES[action["delivers"]]
    )
    if kind not in wanted:
        raise _batch_error(
            "BATCH_DELIVERY_MISMATCH",
            f"{batch_id} asks for {action['action_key']} ({action['delivers']}), "
            f"not a {kind}",
            "deliver it with "
            + " or ".join(
                _DELIVERY_COMMANDS[k].format(batch=batch_id) for k in wanted
            ),
        )
    return batch, row, action


def _with_outcome_hint(view, commands):
    """A per-item batch's printed commands carry the outcome each
    annotation needs input; the legacy shapes are unchanged."""
    if view.get("perItem"):
        return [f"{command} --outcome <addr>=<kind>" for command in commands]
    return commands


def delivery_commands(view, project=None):
    """The commands that deliver one open instruction, as `batch_view` shows
    it: what its request or its category asks for, and every other kind a
    `request` batch accepts. Every one is complete -- the agent it acts as and
    `--apply` included, and the project when `project` names it, so running it
    as printed (with `<file>`, `<slug>`, `<title>`, `<ID>`, `<line>` and
    `<model>` filled) actually delivers."""
    batch, doc = view["batchId"], view["docId"]
    topic = view.get("topic") or "<topic>"
    # The project goes with the agent and `--apply` that make the command
    # complete: the store this view came from may not be the active project.
    flag = "" if not project else f" --project {project}"
    tail = f"{flag} --agent <model> --apply"
    publish = (
        f"expnote methodology doc publish {doc} --from <file> --for-batch {batch}"
        f"{tail}"
    )
    new_doc = (
        f"expnote methodology doc new --topic {topic} --kind report --slug <slug> "
        f'--title "<title>" --from <file> --for-batch {batch}{tail}'
    )
    records = (
        f'expnote methodology batch deliver {batch} --records <ID> '
        f'--note "<line>"{tail}'
    )
    ack = (
        f'expnote methodology batch deliver {batch} --ack --note "<line>"{tail}'
    )
    request = view.get("request")
    if request is not None:
        asked = []
        if request.get("rewrite"):
            asked.append(publish)
        if request.get("research"):
            asked.append(new_doc)
        if not asked:
            # Neither box ticked: the annotations are for the agent to read.
            asked.append(ack)
        return _with_outcome_hint(view, [*asked, records])
    category = view.get("category")
    if category is not None:
        return _with_outcome_hint(
            view,
            {
                "read": [ack],
                "dispatch": [publish, new_doc, records],
                "revise": [publish],
            }.get(category, []),
        )
    delivers = (view.get("action") or {}).get("delivers")
    return _with_outcome_hint(
        view,
        {
            "version": [publish],
            "document": [new_doc],
            "any": [publish, new_doc, records],
            "ack": [ack],
        }.get(delivers, []),
    )


def close_commands(view, project=None):
    """The one line `inbox` gives for a batch: the exact command(s) that close
    it, or the instruction it waits for when it has none yet."""
    flag = "" if not project else f" --project {project}"
    if view.get("state") == "uninstructed":
        return (
            f"expnote methodology batch instruct {view['batchId']} "
            f"--action <key>{flag} (--quote|--choice)"
        )
    commands = delivery_commands(view, project)
    return " or ".join(commands)


def _changed_since(store, rec_id, at):
    """Whether an agent made or changed the record `rec_id` at or after `at`:
    an event of an agent on it (its creation is one). The user's own acts
    (relayed or on the page) and the program's are not an agent's delivery."""
    return (
        store.conn.execute(
            "SELECT 1 FROM record_events WHERE rec_id=? AND at>=? "
            "AND actor LIKE 'agent:%' LIMIT 1",
            (rec_id, at),
        ).fetchone()
        is not None
    )


def _per_item_batch(instruction):
    """Whether an instruction row is a new selected batch (`request.perItem`):
    delivered with one outcome per annotation, never by bulk ack."""
    request = _request_of(instruction) if instruction else None
    return bool(request) and request.get("perItem") is True


def _ann_per_item(store, ann):
    """Whether an annotation belongs to a `perItem` batch."""
    batch_id = ann.get("batch_id") if hasattr(ann, "get") else None
    if not batch_id:
        return False
    try:
        return _per_item_batch(instruction_row(store, batch_id))
    except Exception:  # noqa: BLE001 - a store without batch tables
        return False


def _table_exists(store, name):
    return (
        store.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _plan_exists(store, plan_id):
    """Whether a plan id names something that exists: a record, or a row
    of `plan_links` when that table is present."""
    if store.conn.execute(
        "SELECT 1 FROM records WHERE rec_id=?", (plan_id,)
    ).fetchone() is not None:
        return True
    if _table_exists(store, "plan_links"):
        return (
            store.conn.execute(
                "SELECT 1 FROM plan_links WHERE plan_id=?", (plan_id,)
            ).fetchone()
            is not None
        )
    return False


def _has_agent_reply(store, ann_id):
    """Only a reply after the latest user question can answer it.

    Reply IDs preserve order even when both posts share a timestamp.
    """
    last = store.conn.execute(
        "SELECT author_type FROM annotation_replies WHERE annotation_id=? "
        "ORDER BY reply_id DESC LIMIT 1", (ann_id,),
    ).fetchone()
    return last is not None and last[0] == "agent"


def _fulfilling_since_user(store, ann, outcomes=None):
    """Current evidence for the latest user revision of this thread."""
    if outcomes is None:
        outcomes = _outcomes.outcomes_by_annotation(
            store, [ann["id"]], current_only=True
        )[ann["id"]]
    return _outcomes.fulfilling_outcomes(outcomes, _outcomes.intent_of(ann))


def _delivered_pending_ids(store, anns):
    """Ids of annotations already agent-delivered and not settled:
    status `answered` with a fulfilling outcome since the last user reply
    (incremental progress made by reply, awaiting batch closure)."""
    out = set()
    for ann in anns:
        if ann.get("status") != "answered":
            continue
        if _fulfilling_since_user(store, ann):
            out.add(ann["id"])
    return out


def _batch_progress(store, batch_id):
    """A per-item batch's delivery progress, separating the agent's
    delivery from the user's resolution: {total, delivered, userResolved,
    pendingUserConfirmation, awaitingAgent}. `delivered` counts annotations
    with a fulfilling outcome not superseded by a user follow-up (including
    ones the user has since resolved); `userResolved` the items the user
    settled/dismissed, including those withdrawn before delivery. When
    present, `agentResolved` counts separate agent confirmations.
    `pendingUserConfirmation` counts the delivered rest (delivered, not
    settled; the user owes nothing); `awaitingAgent` the remainder."""
    anns = [
        a
        for a in batch_annotations(store, batch_id)
        if a.get("visibility") == "published"
        and a.get("confirmation") != "corrected"
    ]
    anns = [a for a in anns if not _archived(store, a["id"])]
    by_id = _outcomes.outcomes_by_annotation(
        store, [a["id"] for a in anns], current_only=True
    )
    delivered = resolved = agent_resolved = pending = awaiting = 0
    for ann in anns:
        fulfilling = _fulfilling_since_user(store, ann, by_id.get(ann["id"], []))
        is_delivered = bool(fulfilling) and ann.get("status") in (
            "answered",
            "settled",
            "dismissed",
        )
        if is_delivered:
            delivered += 1
        if ann["status"] in ("settled", "dismissed"):
            resolved += int(ann.get("status_by") == "user")
            agent_resolved += int(ann.get("status_by") == "agent")
        elif is_delivered:
            pending += 1
        else:
            awaiting += 1
    return {
        "total": len(anns),
        "delivered": delivered,
        "userResolved": resolved,
        **({"agentResolved": agent_resolved} if agent_resolved else {}),
        "pendingUserConfirmation": pending,
        "awaitingAgent": awaiting,
    }


# When the text of a version last changed: its own `created_at`, or the
# latest amendment's (schema v30); a version amended after a batch or an
# annotation counts as published after it.
_VERSION_CHANGED_SQL = (
    "SELECT v.version_seq, MAX(v.created_at, COALESCE((SELECT MAX(a.created_at) "
    "FROM doc_version_amends a WHERE a.doc_id=v.doc_id "
    "AND a.version_seq=v.version_seq), '')) AS created_at, d.topic_id, "
    "d.created_at AS doc_created FROM doc_versions v JOIN discussion_docs d "
    "ON d.doc_id=v.doc_id WHERE v.doc_id=? AND v.version_seq=?"
)


def _outcome_row(store, doc_id, version_seq):
    return store.conn.execute(_VERSION_CHANGED_SQL, (doc_id, version_seq)).fetchone()


def _amended_since(store, doc_id, version_seq, since) -> bool:
    """Whether version `version_seq` of `doc_id` was amended at or after
    `since`: such a fix counts as a newer version for the `revised` rule."""
    if version_seq is None or not since:
        return False
    return bool(
        store.conn.execute(
            "SELECT 1 FROM doc_version_amends WHERE doc_id=? AND version_seq=? "
            "AND created_at>=? LIMIT 1",
            (doc_id, int(version_seq), since),
        ).fetchone()
    )


def _newer_text(store, doc_id, target_seq, base_seq, since) -> bool:
    """A newer text of the annotated version: a later version, or the same one
    amended since `since`."""
    target_seq = int(target_seq or 0)
    return target_seq > base_seq or (
        target_seq == base_seq and _amended_since(store, doc_id, base_seq, since)
    )


def _check_outcome_target(  # fmt: skip
    store, batch, batch_topic, since, kind, target, *, fulfilling
):
    """A mismatch message for an outcome target. A fulfilling target must be
    the delivery's own result: a version of the topic published after the
    batch (a `version` instruction only its own document), or a record of
    `DELIVERED_KINDS` an agent made or changed after the batch. A
    non-fulfilling target (an answer naming the version it speaks of) is
    only checked to exist in the topic."""
    if target.get("docId"):
        found = _outcome_row(store, target["docId"], target.get("versionSeq"))
        if found is None:
            return (
                f"no version {target.get('versionSeq')} of {target['docId']} "
                "for the outcome target"
            )
        if found["topic_id"] != batch_topic:
            return f"{target['docId']} is not a document of topic {batch_topic}"
        if kind == "revised" and (
            target["docId"] != batch["doc_id"]
            or not _newer_text(
                store, batch["doc_id"], target["versionSeq"], batch["version_seq"],
                since,
            )
        ):
            return "a revision must name a newer version of the annotated document"
        if fulfilling and found["created_at"] < since:
            return (
                f"{target['docId']} v{target['versionSeq']} was published "
                f"before {batch['batch_id']}"
            )
    if target.get("recordId"):
        if fulfilling:
            found_kind = _kind(store, target["recordId"])
            if found_kind not in DELIVERED_KINDS:
                return (
                    f"{target['recordId']} is a {found_kind}, not a record "
                    "an outcome can name as its result"
                )
            if not _changed_since(store, target["recordId"], since):
                return (
                    f"{target['recordId']} was not made or changed by an "
                    f"agent after {batch['batch_id']}"
                )
        else:
            _kind(store, target["recordId"])
    if target.get("planId") and not _plan_exists(store, target["planId"]):
        return f"no plan {target['planId']} for the outcome target"
    return None


def _validate_batch_outcomes(
    store,
    batch,
    batch_topic,
    since,
    kind,
    doc,
    version,
    records,
    outcomes,
    default_note,
    per_item=False,
):
    """Normalise a per-item delivery's outcomes: one per annotation the
    delivery must still cover (published, unsettled, unarchived, and not
    already delivered incrementally by a reply), each fulfilling its intent
    or recording `needs_review`. Returns [{annotation_id, kind, note,
    target, fulfilled, settle, pending_user}] in batch order, plus a
    `duplicate` entry for an outcome naming an already-delivered item
    (accepted so a later closure need not re-record its evidence).

    A fulfilling outcome on a workflow-v2 annotation (explicit intent or
    a per-item batch) is `pending_user`: the delivery marks it `answered`
    (delivered, not settled) and never settles it. Only a legacy
    annotation `settle`s on delivery. A question's `answered` outcome
    needs answer text of its own -- an individual outcome note or an
    existing agent reply: a bulk `--ack`/`--note` (or the derived-kind
    default) cannot masquerade as its answer."""
    from expnote.research.annotation_address import resolve_annotation

    anns = batch_annotations(store, batch["batch_id"])
    _pending = _delivered_pending_ids(store, anns)
    already = {
        a["id"]
        for a in anns
        if a["id"] in _pending and _outcomes.is_workflow_v2(a, per_item)
    }
    required = {}
    for ann in anns:
        if (
            ann["visibility"] != "published"
            or ann["status"] in ("settled", "dismissed")
            or ann.get("confirmation") == "corrected"
            or _archived(store, ann["id"])
            or ann["id"] in already
        ):
            continue
        required[ann["id"]] = ann
    if not isinstance(outcomes, (list, tuple)):
        raise _usage("a delivery's outcomes are a list, one per annotation")
    by_id = {}
    for item in outcomes:
        if not isinstance(item, dict):
            raise _usage("each outcome is {annotation, kind?, note?, target?}")
        ref = (
            item.get("annotation")
            or item.get("annotation_id")
            or item.get("id")
            or item.get("addr")
            or item.get("address")
        )
        if not isinstance(ref, str) or not ref.strip():
            raise _usage("each outcome names its annotation (id or address)")
        ann = resolve_annotation(store, ref.strip())
        if ann["id"] not in required and ann["id"] not in already:
            raise _batch_error(
                "OUTCOME_ANNOTATION_MISMATCH",
                f"{ref} is not an annotation {batch['batch_id']} still "
                "awaits a delivery outcome for (settled, archived or "
                "another batch's)",
            )
        if ann["id"] in by_id:
            raise _batch_error(
                "OUTCOME_DUPLICATE", f"{ann['id']} has two outcomes in one delivery"
            )
        by_id[ann["id"]] = item
    missing = [ann_id for ann_id in required if ann_id not in by_id]
    if missing:
        raise ResearchError(
            "BATCH_OUTCOMES_INCOMPLETE",
            f"{batch['batch_id']} is delivered per annotation; no outcome "
            f"was given for {', '.join(missing)}",
            exit_code=5,
            remediation="give one outcome per annotation (--outcome <addr>=<kind> "
            "or --outcomes-file); needs_review records why an item cannot "
            "be done",
            details={"missing": missing},
        )
    checked = []
    for ann_id, ann in required.items():
        item = by_id[ann_id]
        intent = _outcomes.intent_of(ann)
        okind = item.get("kind")
        if okind is None or okind == "":
            okind = _outcomes.kind_for_intent(intent, kind)
            if okind is None:
                raise _batch_error(
                    "OUTCOME_KIND_MISMATCH",
                    f"{ann_id} ({intent}) cannot be fulfilled by a {kind} "
                    "delivery; give its outcome explicitly, or needs_review",
                )
        okind = _outcomes.check_kind(okind)
        fulfilled = okind != "needs_review"
        workflow_v2 = _outcomes.is_workflow_v2(ann, per_item)
        if fulfilled and okind not in _outcomes.FULFILLING[intent]:
            raise _batch_error(
                "OUTCOME_KIND_MISMATCH",
                f"{ann_id} asks for a {intent}; a {okind} outcome does not "
                f"fulfil it ({', '.join(_outcomes.FULFILLING[intent])} "
                "fulfil it, needs_review records why it cannot be done)",
                "deliver what the intent asks for, or record needs_review "
                "with the reason and leave the decision to the user",
            )
        target = _outcomes.check_target(item.get("target"))
        if kind in ("version", "document"):
            if okind == "revised":
                if not target:
                    target = {"docId": doc, "versionSeq": version}
                elif (target.get("docId"), target.get("versionSeq")) != (doc, version):
                    raise _batch_error(
                        "OUTCOME_TARGET_MISMATCH",
                        f"{ann_id}'s revised outcome names "
                        f"{target.get('docId')} v{target.get('versionSeq')}, not "
                        f"the delivered {doc} v{version}",
                    )
            elif okind == "researched" and not target:
                target = {"docId": doc, "versionSeq": version}
            # `answered`/`linked` get no auto target: the delivered version
            # is not, by itself, the answer (or a bare link to it).
        elif kind == "records" and okind == "researched" and not target:
            target = {"recordId": records[0]}
        target = _outcomes.check_target(target, okind)
        individual_note = item.get("note")
        if (
            intent == "question"
            and okind == "answered"
            and not _filled(individual_note)
            and not _has_agent_reply(store, ann_id)
        ):
            raise _batch_error(
                "OUTCOME_ANSWER_REQUIRED",
                f"{ann_id} is a question; an answered outcome needs its "
                "answer text (an individual --outcome-note, or an existing "
                "agent reply), not the delivery's bulk note or a derived "
                "default",
                "pass --outcome-note <addr>=<the answer>, reply first, or "
                "record needs_review with the reason",
            )
        note_text = individual_note
        if not _filled(note_text):
            note_text = default_note
        if not _filled(note_text):
            raise _usage(
                f"the outcome for {ann_id} needs its note",
                "pass --note, or a note per outcome",
                code="USAGE_EMPTY_TEXT",
            )
        mismatch = _check_outcome_target(
            store, batch, batch_topic, since, okind, target, fulfilling=fulfilled
        )
        if mismatch:
            raise _batch_error("OUTCOME_TARGET_MISMATCH", mismatch)
        checked.append(
            {
                "annotation_id": ann_id,
                "kind": okind,
                "note": str(note_text).strip(),
                "target": target,
                "intent": intent,
                "fulfilled": fulfilled,
                # Legacy fulfilment settles; workflow-v2 fulfilment is an
                # agent delivery that leaves the item unsettled.
                "settle": fulfilled and not workflow_v2,
                "pending_user": fulfilled and workflow_v2,
            }
        )
    for ann in anns:
        if ann["id"] in already and ann["id"] in by_id:
            checked.append(
                {
                    "annotation_id": ann["id"],
                    "kind": by_id[ann["id"]].get("kind") or "answered",
                    "note": "",
                    "target": {},
                    "intent": _outcomes.intent_of(ann),
                    "fulfilled": True,
                    "settle": False,
                    "pending_user": True,
                    "duplicate": True,
                }
            )
    return checked


def deliver_batch(store, batch_id, *, by, doc=None, version=None, records=(),
                  note="", topic=None, ack=False, outcomes=None):  # fmt: skip
    """The agent delivers what an open instruction asks for, which closes it
    and settles the batch's open annotations (status_by agent, each its own
    basis; archived ones are not changed).

    A document version (`doc`, `version`): a new version of the batch's
    document (`version`), a new document of its topic (`document`), or for
    `any` a version of a document of the topic; published after the batch.
    `records`: ids of Rulings, Decisions, Questions, Findings or Risks an
    agent made or changed after the batch was published (`_changed_since`;
    the user's own acts do not count; `any` only). `ack` acknowledges a
    `read` batch: it asks for no document and no record, only the agent's
    line that it read the annotations. `note` is the agent's line about the
    delivery, required with records and with `ack`. A delivery of another
    kind than the instruction asks for is BATCH_DELIVERY_MISMATCH. `topic`,
    when given, is the topic the caller acts in (`respond --topic`): a batch
    of another topic is BATCH_DELIVERY_MISMATCH.

    `outcomes` delivers per annotation ({annotation, kind?, note?, target?}
    per item; the kind defaults to the one the delivery fulfils for the
    annotation's intent). A batch published with `request.perItem` must be
    delivered with outcomes covering every annotation it still awaits: a
    bulk delivery without them is BATCH_PER_ITEM_REQUIRED, so an `ack` can
    never cover an undelivered question, revision or research item. Each
    outcome fulfils its intent (`annotation_outcomes.FULFILLING`) or records
    `needs_review` (the agent cannot do it; the annotation stays open and
    reappears in `inbox` under `followUps`). A fulfilled workflow-v2
    annotation (per-item batch or explicit intent) is marked `answered`
    (delivered, not settled) -- agent delivery never settles it;
    `delivered`/`pendingUserConfirmation` in the result name those ids and
    `batch` carries `progress` (delivered vs user-resolved). An item
    already delivered incrementally by a reply needs no second outcome:
    naming it again is accepted without duplicating its evidence, and
    once every remaining item is so delivered the batch closes with no
    new outcomes. A legacy batch delivered without outcomes (or with
    outcomes on legacy annotations) keeps the old behaviour -- fulfilled
    annotations settle, and it records none without outcomes."""
    actor = _agent_only(by, "delivering a batch")
    records = list(dict.fromkeys(records or ()))
    if ack and (records or doc is not None):
        raise _usage(
            "an acknowledgement names no document and no record",
            "pass --ack alone, or deliver what the batch asks for",
        )
    if records and doc is not None:
        raise _usage("a delivery is a document version or records, not both")
    if not ack and not records and doc is None:
        raise _usage("a delivery names a document version or records")
    with write(store):
        batch = _batch(store, batch_id)
        _refuse_overview_batch(store, batch, "delivering a batch")
        batch_topic = store.conn.execute(
            "SELECT topic_id FROM discussion_docs WHERE doc_id=?", (batch["doc_id"],)
        ).fetchone()[0]
        if topic is not None and topic != batch_topic:
            raise _batch_error(
                "BATCH_DELIVERY_MISMATCH",
                f"{batch_id} is a batch of topic {batch_topic}, not of {topic}",
                f"deliver it in its own topic: respond --topic {batch_topic}",
            )
        since = batch["published_at"] or ""
        row = None
        if ack:
            kind = "ack"
            if not _filled(note):
                raise _usage(
                    "an acknowledgement says in one line that the batch was "
                    "read",
                    "pass --note",
                    code="USAGE_EMPTY_TEXT",
                )
        elif records:
            kind = "records"
            if not _filled(note):
                raise _usage(
                    "a delivery of records says in one line what was done",
                    "pass --note",
                    code="USAGE_EMPTY_TEXT",
                )
        else:
            row = store.conn.execute(_VERSION_CHANGED_SQL, (doc, version)).fetchone()
            if row is None:
                raise _not_found(f"no version {version} of {doc}")
            kind = (
                "document" if version == 1 and doc != batch["doc_id"] else "version"
            )
        _batch_row, instruction, action = open_instruction(store, batch_id, kind)
        mismatch = None
        if kind == "records":
            for rec_id in records:
                found = _kind(store, rec_id)
                if found not in DELIVERED_KINDS:
                    mismatch = f"{rec_id} is a {found}, not a record a batch delivers"
                elif not _changed_since(store, rec_id, since):
                    mismatch = (
                        f"{rec_id} was not made or changed by an agent after "
                        f"{batch_id}"
                    )
                if mismatch:
                    break
        elif kind == "ack":
            pass
        elif row["topic_id"] != batch_topic:
            mismatch = f"{doc} is not a document of {batch_id}'s topic {batch_topic}"
        elif kind == "version" and action["delivers"] == "version" and (
            doc != batch["doc_id"]
        ):
            mismatch = f"{batch_id} asks for a new version of {batch['doc_id']}"
        elif row["created_at"] < since or (
            kind == "document" and row["doc_created"] < since
        ):
            mismatch = f"{doc} v{version} was published before {batch_id}"
        if mismatch:
            raise _batch_error("BATCH_DELIVERY_MISMATCH", mismatch)
        checked_outcomes = None
        per_item = _per_item_batch(instruction)
        if outcomes is not None:
            fallback = (note or "").strip() or (
                f"Delivered with {doc} v{version}"
                if kind in ("version", "document")
                else "Delivered."
            )
            checked_outcomes = _validate_batch_outcomes(
                store, batch, batch_topic, since, kind, doc, version, records,
                outcomes, fallback, per_item=per_item,
            )  # fmt: skip
        elif per_item:
            _anns = [
                a
                for a in batch_annotations(store, batch_id)
                if a.get("visibility") == "published"
                and a.get("status") not in ("settled", "dismissed")
                and a.get("confirmation") != "corrected"
            ]
            _awaiting = {
                a["id"] for a in _anns if not _archived(store, a["id"])
            }
            if _awaiting <= _delivered_pending_ids(store, _anns):
                # Every remaining item was delivered incrementally by
                # reply; this delivery only closes the batch.
                checked_outcomes = []
            else:
                raise _batch_error(
                    "BATCH_PER_ITEM_REQUIRED",
                    f"{batch_id} is delivered per annotation; a bulk {kind} "
                    "delivery would cover items it has not fulfilled",
                    "give one outcome per annotation (--outcome <addr>=<kind>, "
                    "--outcomes-file), needs_review where an item cannot be done",
                )
        at = now_iso()
        store.conn.execute(
            "UPDATE batch_instructions SET status='closed', delivered_doc=?, "
            "delivered_seq=?, delivered_records_json=?, delivery_note=?, "
            "closed_by=?, closed_at=? WHERE batch_id=?",
            (
                doc if kind not in ("records", "ack") else None,
                version if kind not in ("records", "ack") else None,
                _json(records),
                (note or "").strip(),
                actor,
                at,
                batch_id,
            ),
        )
        recorded = []
        settled = []
        delivered_pending = []
        needs_review_ids = []
        if checked_outcomes is not None:
            for outcome in checked_outcomes:
                if outcome.get("duplicate"):
                    delivered_pending.append(outcome["annotation_id"])
                    continue
                recorded.append(
                    _outcomes.record_outcome(
                        store,
                        outcome["annotation_id"],
                        outcome["kind"],
                        note=outcome["note"],
                        target=outcome["target"],
                        actor=actor,
                    )
                )
                if not outcome["fulfilled"]:
                    needs_review_ids.append(outcome["annotation_id"])
                    continue
                ann = store.get("annotations", outcome["annotation_id"])
                if (
                    ann["status"] in ("open", "needs_research", "answered")
                    and ann.get("confirmation") != "corrected"
                    and not _archived(store, ann["id"])
                ):
                    if outcome["pending_user"]:
                        store.status(
                            ann["id"],
                            expected_version=ann["version"],
                            status="answered",
                            status_by="agent",
                        )
                        delivered_pending.append(ann["id"])
                    else:
                        store.status(
                            ann["id"],
                            expected_version=ann["version"],
                            status="settled",
                            status_by="agent",
                            basis=ann["id"],
                        )
                        settled.append(ann["id"])
        else:
            settled = _settle_batch(store, batch_id, "agent")
        _event(
            store,
            batch_id,
            "deliver",
            actor,
            before=instruction,
            after={
                **instruction_row(store, batch_id),
                "settled": settled,
                **(
                    {
                        "delivered": delivered_pending,
                        "pendingUserConfirmation": delivered_pending,
                        "needsReview": needs_review_ids,
                    }
                    if checked_outcomes is not None
                    else {}
                ),
                **({"outcomes": recorded} if recorded else {}),
            },
        )
        result = {"batch": batch_view(store, batch_id), "settled": settled}
        if checked_outcomes is not None:
            result["delivered"] = delivered_pending
            result["pendingUserConfirmation"] = list(delivered_pending)
            result["needsReview"] = needs_review_ids
        if recorded:
            result["outcomes"] = recorded
        return result


REPLY_STATUSES = ("answered", "settled")
# The origins of an annotation the user wrote (or had relayed): the only ones
# an agent may settle on (the schema's basis triggers enforce the same set).
USER_ORIGINS = ("ui", "external_edit", "relayed", "import")


def _reply_outcome(store, ann, intent, status, outcome, target, per_item=False):
    """(kind, target, status) for a reply's recorded outcome. A plain reply
    records `answered`; a fulfilling reply records the kind that fulfils
    the intent (`revised`/`researched` name their target). Strict intent
    checks apply to an explicit intent, an explicit outcome or a per-item
    batch; a legacy annotation (intent derived from its category) settles
    as before. A workflow-v2 annotation (explicit intent or per-item) is
    never settled by the reply itself. A fulfilling reply maps to
    `answered`, whatever --status was asked for."""
    explicit = (
        ann.get("intent") in _outcomes.INTENTS or outcome is not None or per_item
    )
    workflow_v2 = _outcomes.is_workflow_v2(ann, per_item)
    if outcome is not None:
        okind = _outcomes.check_kind(outcome)
    elif status == "settled" and explicit and intent == "revision":
        okind = "revised"
    elif status == "settled" and explicit and intent == "research":
        okind = "researched"
    else:
        okind = "answered"
    otarget = _outcomes.check_target(target, okind)
    if okind == "needs_review" and status is not None:
        raise _batch_error(
            "OUTCOME_KIND_MISMATCH",
            "a needs_review outcome leaves the annotation open for the user; "
            "it carries no answered/settled status",
            "reply without --status and let the outcome record why",
        )
    if okind == "ack" and intent != "comment":
        raise _batch_error(
            "OUTCOME_KIND_MISMATCH",
            f"{ann['id']} asks for a {intent}; confirming it was read "
            "(ack) cannot fulfil it",
            "answer it, deliver what it asks for, or record needs_review",
        )
    if okind in ("revised", "researched") and status == "answered" and not workflow_v2:
        raise _batch_error(
            "OUTCOME_KIND_MISMATCH",
            f"a {okind} outcome fulfils the annotation; it cannot ride on "
            "an answered status",
            "settle the reply, or record answered",
        )
    if status == "settled" and okind not in _outcomes.FULFILLING[intent]:
        if explicit or intent not in ("revision", "research"):
            raise _batch_error(
                "OUTCOME_KIND_MISMATCH",
                f"{ann['id']} asks for a {intent}; a {okind} reply cannot "
                f"settle it ({', '.join(_outcomes.FULFILLING[intent])} "
                "fulfil it; needs_review leaves it open)",
                "deliver what the intent asks for, or answer without settling",
            )
    fulfilled = okind in _outcomes.FULFILLING[intent]
    if otarget.get("docId"):
        found = _outcome_row(store, otarget["docId"], otarget.get("versionSeq"))
        if found is None:
            raise _batch_error(
                "OUTCOME_TARGET_MISMATCH",
                f"no version {otarget.get('versionSeq')} of "
                f"{otarget['docId']} for the outcome target",
            )
        ann_topic = ann.get("topic_id")
        if not ann_topic and ann.get("doc_id"):
            own = _outcome_row(store, ann["doc_id"], ann.get("version_seq"))
            ann_topic = own["topic_id"] if own else None
        if ann_topic and found["topic_id"] != ann_topic:
            raise _batch_error(
                "OUTCOME_TARGET_MISMATCH",
                f"{otarget['docId']} is not a document of topic {ann_topic}",
            )
        if okind == "revised":
            if ann.get("doc_id") and otarget["docId"] != ann["doc_id"]:
                raise _batch_error(
                    "OUTCOME_TARGET_MISMATCH",
                    f"a revised outcome for {ann['id']} must name a new "
                    f"version of its own document {ann['doc_id']}, not "
                    f"{otarget['docId']}",
                    "name the revised version of the annotated document",
                )
            if ann.get("version_seq") is not None and not _newer_text(
                store,
                ann["doc_id"],
                otarget.get("versionSeq"),
                ann["version_seq"],
                # An amendment counts once the annotation was sent (a draft
                # can be written long before it is published).
                ann.get("published_at") or ann.get("created_at"),
            ):
                raise _batch_error(
                    "OUTCOME_TARGET_MISMATCH",
                    f"a revised outcome for {ann['id']} must name a version "
                    f"newer than v{ann['version_seq']} (the annotated "
                    f"version), or that version amended after it, not "
                    f"v{otarget.get('versionSeq')}",
                    "publish the revision (or amend the version), then name "
                    "its version",
                )
        if okind == "researched" and fulfilled and ann.get("created_at"):
            if (found["created_at"] or "") < ann["created_at"]:
                raise _batch_error(
                    "OUTCOME_TARGET_MISMATCH",
                    f"{otarget['docId']} v{otarget.get('versionSeq')} was "
                    f"published before {ann['id']}; it cannot carry its "
                    "research",
                    "name the report written for this annotation, or "
                    "record needs_review",
                )
    if otarget.get("recordId"):
        found_kind = _kind(store, otarget["recordId"])
        if fulfilled and found_kind not in DELIVERED_KINDS:
            raise _batch_error(
                "OUTCOME_TARGET_MISMATCH",
                f"{otarget['recordId']} is a {found_kind}, not a record "
                "an outcome can name as its result",
            )
        if (
            okind == "researched"
            and fulfilled
            and ann.get("created_at")
            and not _changed_since(store, otarget["recordId"], ann["created_at"])
        ):
            raise _batch_error(
                "OUTCOME_TARGET_MISMATCH",
                f"{otarget['recordId']} was not made or changed by an "
                f"agent after {ann['id']}; it cannot carry its research",
                "name the record written for this annotation, or record "
                "needs_review",
            )
    if otarget.get("planId") and not _plan_exists(store, otarget["planId"]):
        raise _batch_error(
            "OUTCOME_TARGET_MISMATCH",
            f"no plan {otarget['planId']} for the outcome target",
        )
    if okind == "needs_review":
        status = None
    elif workflow_v2 and fulfilled:
        status = "answered"
    elif okind in ("revised", "researched") and status is None:
        status = "settled"
    return okind, otarget, status


def reply_to_annotation(store, ref, *, body, by, status=None, outcome=None,
                        target=None):  # fmt: skip
    """The agent's reply to a published annotation, by address or legacy id.

    The reply is append-only: it never changes the annotation's text. `status`
    (answered or settled) also moves the annotation, by the agent; settling
    needs a basis, and an agent settles on the user's own annotation (as a
    delivery does), never on one an agent wrote (`SETTLE_NEEDS_USER_BASIS`).
    A `read` batch whose annotations are all settled by replies closes: what
    it asked for (reading them) has been done.

    Every agent reply also records an annotation outcome: `answered` for a
    plain or answering reply, the fulfilling kind when it fulfils the
    intent (`outcome` overrides it, with `target` naming a version, record
    or plan; `needs_review` records why the annotation cannot be done and
    settles nothing). Outcomes are delivery records, so only a handed-over
    item gets one: a reply in a thread an agent opened, or on a saved
    annotation before "Review complete", is discussion and records none
    (`outcome` is refused there). A fulfilling reply to a revision/research annotation
    needs the fulfilling outcome with its target -- a `revised` target must
    be a newer version of the annotated document itself, and a bare
    `linked` never fulfils a question or research; merely answering or
    confirming it was read cannot fulfil it (OUTCOME_KIND_MISMATCH).

    On a workflow-v2 annotation (explicit intent or per-item batch) a
    fulfilling reply is incremental agent progress: it marks the
    annotation `answered` (delivered, not settled), however `--status`
    was asked, and a later batch delivery closes the batch without
    re-recording that evidence. The agent may separately settle it with
    `confirm-delivered`. A user follow-up requeues it. Legacy annotations without
    an explicit intent settle on a reply as before.

    Returns {annotation, reply, closedBatchIds, outcome,
    pendingUserConfirmation}."""
    from expnote.research.annotation_address import resolve_annotation

    actor = _agent_only(by, "replying to an annotation")
    if status is not None and status not in REPLY_STATUSES:
        raise _usage(
            f"a reply's status is {' or '.join(REPLY_STATUSES)}, not {status!r}",
            "leave --status out to reply without moving the annotation",
            code="USAGE_BAD_OPTION",
        )
    if not isinstance(body, str) or not body.strip():
        raise _usage(
            "a reply needs its body",
            "pass --body-file with the Markdown (and LaTeX) you are sending",
            code="USAGE_EMPTY_TEXT",
        )
    with write(store):
        ann = resolve_annotation(store, ref, published=True)
        from expnote.research.annotation_store import review_pending

        pending = review_pending(ann)
        if pending and (status is not None or outcome is not None):
            raise ResearchError(
                "REVIEW_NOT_COMPLETE",
                f"{ann['id']} is part of a review the user has not completed; a "
                "reply discusses it and cannot settle or deliver it",
                exit_code=5,
                remediation="reply without --status and --outcome; deliver it "
                "once the user's Review complete puts it in a batch",
            )
        # A thread an agent opened asks nothing of anyone to deliver.
        agent_thread = ann.get("author_type") == "agent" and not ann.get("batch_id")
        if agent_thread and (outcome is not None or target is not None):
            raise ResearchError(
                "AGENT_THREAD_NO_OUTCOME",
                f"{ann['id']} is a thread an agent opened; a reply discusses it "
                "and records no delivery outcome",
                exit_code=5,
                remediation="reply without --outcome",
            )
        discussion = pending or agent_thread
        per_item = _ann_per_item(store, ann)
        # An Overview request has no batch to deliver: the reply reports the
        # revision, or what the research found.
        request_done = (
            not agent_thread
            and ann.get("topic_id") is None
            and ann.get("intent") in ("revision", "research")
            and outcome != "needs_review"
        )
        if status is None and (ann.get("ask") or request_done):
            # A question the user asked while reading gets its answer: the ask
            # leaves the agent's list until the user replies again.
            status = "answered"
        intent = _outcomes.intent_of(ann)
        okind, otarget = None, None
        if not discussion:
            okind, otarget, status = _reply_outcome(
                store, ann, intent, status, outcome, target, per_item=per_item
            )
        if _archived(store, ann["id"]):
            raise ResearchError(
                "ARCHIVED",
                f"{ann['id']} is archived: this project is adopted into the new "
                "model, and its old annotations are read-only archive",
                exit_code=5,
            )
        if status == "settled":
            _refuse_overview_annotation(store, ann["id"], "settling it")
        if status == "settled" and ann.get("origin") not in USER_ORIGINS:
            raise _usage(
                f"{ann['id']} was written by an agent, so it is no basis to "
                "settle on",
                "settle on one of the user's annotations, or answer instead of "
                "settling",
                code="SETTLE_NEEDS_USER_BASIS",
            )
        reply = store.reply(
            ann["id"],
            expected_version=ann["version_sha256"],
            expected_ann_version=ann["version"],
            body=body,
            author_type="agent",
            author_id=actor,
            author_model=actor.removeprefix("agent:"),
            status=status,
            basis=ann["id"] if status == "settled" else None,
        )
        note = next(
            (line.strip() for line in body.splitlines() if line.strip()), ""
        )
        recorded = None
        if status == "answered" and okind in _outcomes.FULFILLING[intent]:
            # Incremental progress already recorded with this evidence:
            # the reply thread carries the new text, the outcome is not
            # duplicated (a later batch closure reuses it as-is).
            for prior in _fulfilling_since_user(store, ann):
                if (
                    prior.get("kind") == okind
                    and prior.get("target") == otarget
                    and prior.get("note") == note
                ):
                    recorded = prior
                    break
        if recorded is None and not discussion:
            recorded = _outcomes.record_outcome(
                store,
                ann["id"],
                okind,
                note=note,
                target=otarget,
                actor=actor,
            )
        closed = []
        if status == "settled":
            batch_id = _close_read_batch(store, ann["id"], actor)
            if batch_id is not None:
                closed.append(batch_id)
        return {
            "annotation": agent_products.with_author(
                store.get("annotations", ann["id"])
            ),
            "reply": agent_products.with_author(reply),
            "outcome": recorded,
            "pendingUserConfirmation": bool(
                status == "answered"
                and _outcomes.is_workflow_v2(ann, per_item)
                and okind in _outcomes.FULFILLING[intent]
            ),
            "closedBatchIds": closed,
        }


def confirm_delivered_annotation(store, ref, *, by):
    """The agent settles an annotation it has already delivered (optional
    housekeeping).

    The explicit counterpart to a delivery: the annotation must be
    `answered` (delivered, not settled) with a
    fulfilling outcome recorded since the user's last word on it -- the
    delivery evidence is the audit basis, and no second reply or outcome
    is written. The annotation settles by the agent, on itself as its
    basis (`status_by` stays `agent`; it is never the user's resolution
    and `batch_view.progress` keeps counting it outside `userResolved`).
    An undelivered, follow-up-reopened or evidence-free `answered` item
    is refused (`NOT_PENDING_CONFIRMATION`): confirming never skips a
    delivery or an unresolved follow-up. Ordinary delivery and reply
    are unchanged -- they leave the item `answered`, and the user can
    settle it or follow up (which requeues it) instead.
    Covers per-item batch annotations and ask-now annotations alike.

    Returns {annotation, confirmedBy, statusBy, statusBasis, evidence,
    pendingUserConfirmation, userResolved, closedBatchIds} plus
    `progress` for a per-item batch annotation."""
    from expnote.research.annotation_address import resolve_annotation

    actor = _agent_only(by, "confirming a delivered annotation")
    with write(store):
        ann = resolve_annotation(store, ref, published=True)
        if _archived(store, ann["id"]):
            raise ResearchError(
                "ARCHIVED",
                f"{ann['id']} is archived: this project is adopted into the new "
                "model, and its old annotations are read-only archive",
                exit_code=5,
            )
        _refuse_overview_annotation(store, ann["id"], "confirming a delivery")
        if ann.get("confirmation") == "corrected":
            raise _batch_error(
                "NOT_PENDING_CONFIRMATION",
                f"{ann['id']} is corrected; there is no delivery to confirm",
            )
        if ann.get("origin") not in USER_ORIGINS:
            raise _usage(
                f"{ann['id']} was written by an agent, so it is no basis to "
                "settle on",
                "confirm a delivered annotation the user wrote",
                code="SETTLE_NEEDS_USER_BASIS",
            )
        evidence = (
            _fulfilling_since_user(store, ann)
            if ann.get("status") == "answered"
            else []
        )
        if ann.get("status") != "answered" or not evidence:
            raise _batch_error(
                "NOT_PENDING_CONFIRMATION",
                f"{ann['id']} is {ann['status']} with "
                + (
                    "no fulfilling outcome since the user's last word"
                    if ann.get("status") == "answered"
                    else "no unsettled delivery"
                )
                + "; only a delivered annotation can be confirmed as delivered",
                "deliver it first (a fulfilling outcome or reply), then "
                "confirm it; a follow-up needs a new delivery",
            )
        store.status(
            ann["id"],
            expected_version=ann["version"],
            status="settled",
            status_by="agent",
            basis=ann["id"],
        )
        _event(
            store,
            ann["id"],
            "confirm-delivered",
            actor,
            before={
                "status": ann["status"],
                "status_by": ann.get("status_by"),
            },
            after={
                "status": "settled",
                "status_by": "agent",
                "status_basis": ann["id"],
                "evidence": [o["seq"] for o in evidence],
            },
        )
        closed = []
        batch_id = _close_read_batch(store, ann["id"], actor)
        if batch_id is not None:
            closed.append(batch_id)
        result = {
            "annotation": store.get("annotations", ann["id"]),
            "confirmedBy": actor,
            "statusBy": "agent",
            "statusBasis": ann["id"],
            "evidence": evidence,
            "pendingUserConfirmation": False,
            "userResolved": False,
            "closedBatchIds": closed,
        }
        if _ann_per_item(store, ann):
            result["progress"] = _batch_progress(store, ann["batch_id"])
        return result


def _close_read_batch(store, ann_id, actor):
    """Close the `read` batch an annotation belongs to once every annotation
    it holds is settled; the agent's replies did what it asked. Returns the
    batch id when this call closed it, else None."""
    ann = store.get("annotations", ann_id)
    batch_id = ann.get("batch_id")
    if not batch_id:
        return None
    row = instruction_row(store, batch_id)
    if row is None or row["status"] != "open":
        return None
    action = _action(store, row["action_key"], enabled=False)
    if action["delivers"] != "ack":
        return None
    for other in batch_annotations(store, batch_id):
        if other["status"] not in ("settled", "dismissed"):
            return None
    at = now_iso()
    store.conn.execute(
        "UPDATE batch_instructions SET status='closed', closed_by=?, closed_at=? "
        "WHERE batch_id=?",
        (actor, at, batch_id),
    )
    _event(
        store,
        batch_id,
        "close",
        actor,
        before=row,
        after=instruction_row(store, batch_id),
    )
    return batch_id


def set_batch_action(store, key, *, by, label=None, delivers=None,
                     needs_text=None, ordinal=None, enabled=None):  # fmt: skip
    """Add or change an option of the publish dialog, on the user's words (a
    quote, a terminal choice whose picked option stands for the act `set` and
    whose dialog names the key and shows a new label whole, or a page click).
    A new option needs `label` and `delivers`. What an option delivers is
    fixed once a batch was instructed with it (add another option instead),
    and at least one option stays enabled. Options are never removed; a
    disabled one leaves the dialog."""
    actor, words = _user_only(by, "changes the options of the publish dialog")
    if isinstance(key, str) and key in RESERVED_ACTION_ROWS:
        # The reserved keys are the page's, not the dialog's.
        _unknown_action(store, key)
    if not isinstance(key, str) or not ACTION_KEY.fullmatch(key):
        raise _usage(
            f"an option key is lower-case letters, digits and '-', not {key!r}"
        )
    if label is not None:
        label = _text(label, "the label")
    if delivers is not None and delivers not in DELIVERIES:
        raise _usage(f"delivers is one of {', '.join(DELIVERIES)}, not {delivers!r}")
    if ordinal is not None:
        _whole_number(ordinal, "the ordinal")
    _check_act(words, "set")
    _check_target(words, key)
    if label is not None:
        _check_choice_text(words, label)
    with write(store):
        old = store.conn.execute(
            "SELECT * FROM batch_actions WHERE action_key=?", (key,)
        ).fetchone()
        old = None if old is None else dict(old)
        if old is None:
            if label is None or delivers is None:
                raise _usage(
                    f"a new option {key} needs a label and what it delivers",
                    "pass --label and --delivers",
                )
            new = {
                "action_key": key,
                "label": label,
                "delivers": delivers,
                "needs_text": int(bool(needs_text)),
                "ordinal": ordinal
                if ordinal is not None
                else store.conn.execute(
                    "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM batch_actions"
                ).fetchone()[0],
                "enabled": 1 if enabled is None else int(bool(enabled)),
            }
        else:
            new = dict(old)
            for column, value in (
                ("label", label),
                ("delivers", delivers),
                ("needs_text", None if needs_text is None else int(bool(needs_text))),
                ("ordinal", ordinal),
                ("enabled", None if enabled is None else int(bool(enabled))),
            ):
                if value is not None:
                    new[column] = value
            if new == old:
                raise _conflict(f"option {key} already is as given")
            if new["delivers"] != old["delivers"] and store.conn.execute(
                "SELECT 1 FROM batch_instructions WHERE action_key=?", (key,)
            ).fetchone():
                raise _conflict(
                    f"batches were instructed with {key}; what it delivers stays",
                    "add an option with another key",
                    code="BATCH_ACTION_IN_USE",
                )
        words_id = record_words(store, words)
        if old is None:
            store.conn.execute(
                "INSERT INTO batch_actions(action_key, label, delivers, needs_text, "
                "ordinal, enabled) VALUES(?,?,?,?,?,?)",
                tuple(new[c] for c in (
                    "action_key", "label", "delivers", "needs_text", "ordinal",
                    "enabled",
                )),  # fmt: skip
            )
        else:
            store.conn.execute(
                "UPDATE batch_actions SET label=?, delivers=?, needs_text=?, "
                "ordinal=?, enabled=? WHERE action_key=?",
                (
                    new["label"],
                    new["delivers"],
                    new["needs_text"],
                    new["ordinal"],
                    new["enabled"],
                    key,
                ),
            )
        if not batch_actions(store):
            raise _conflict(
                "the publish dialog keeps at least one enabled option",
                "enable another option first",
            )
        _event(
            store,
            f"batch-action:{key}",
            "set",
            actor,
            words_id=words_id,
            before=old,
            after=new,
        )
        return new


# ---- reading ------------------------------------------------------------------------


def links(store, rec_id, *, include_removed=False):
    """dict(out, in): the links from and to a record, oldest first."""
    _kind(store, rec_id)
    where = "" if include_removed else " AND removed_at IS NULL"
    return {
        side: [
            dict(r)
            for r in store.conn.execute(
                f"SELECT * FROM links WHERE {column}=?{where} ORDER BY link_id",
                (rec_id,),
            )
        ]
        for side, column in (("out", "src"), ("in", "dst"))
    }


def sources(store, rec_id, *, include_removed=False):
    """The record's source references, oldest first."""
    return source_rows(store.conn, rec_id, include_removed=include_removed)


def source_rows(conn, rec_id, *, include_removed=False):
    where = "" if include_removed else " AND removed_at IS NULL"
    return [
        dict(r)
        for r in conn.execute(
            f"SELECT * FROM source_refs WHERE rec_id=?{where} ORDER BY ref_id",
            (rec_id,),
        )
    ]


def events(store, rec_id):
    """The record's events, oldest first."""
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT * FROM record_events WHERE rec_id=? ORDER BY seq", (rec_id,)
        )
    ]


def words(store, words_id):
    row = store.conn.execute(
        "SELECT * FROM user_words WHERE words_id=?", (words_id,)
    ).fetchone()
    if row is None:
        raise _not_found(f"no user words {words_id}")
    return dict(row)


def _object_title(store, kind, table, column, ident):
    """The title of an object that is not a record (None for briefs, batches)."""
    if kind == "term":
        return store.conn.execute(
            f"SELECT term FROM {table} WHERE {column}=?", (ident,)
        ).fetchone()[0]
    if kind == "agreement":
        text = store.conn.execute(
            f"SELECT text FROM {table} WHERE {column}=?", (ident,)
        ).fetchone()[0]
        return _one_line(text)
    return None


def _archived_id(store, ident):
    """3.15 step 4, in one place: an old id the adopted project's archive holds
    (`N5`, `map:<topic>:N5`, `R1`, `#101`, `D-101`, `DEC-101`,
    `decision:<scope>:101`), or None for anything else.

    The hook is narrow on purpose: `methodology_adopt` imports this module, so
    it is imported here, at the one point a lookup has failed.
    """
    from expnote.research import methodology_adopt

    return methodology_adopt.resolve(store, ident)


def resolve_id(store, ident):
    """Find any id (3.15 steps 1-4): a record, then the objects that are not
    records (briefs, batches, glossary terms, working agreements), then an alias,
    then an old id the adopted project's archive holds (`N5`, `R1`, `#101`).
    An annotation address (scoped or legacy `ANN-…`) resolves first, with
    `via='address'`.

    Returns dict(id, kind, via, title, table, shadowed) for every path: `via`
    is record, table or alias; `table` is 'records' for a record or an alias
    and the object's own table otherwise; `title` is None for briefs and
    batches. A topic's or a document's title is read from its own table:
    `records.title` is the title when the record was created. `shadowed`
    lists the records an alias spelled like `ident` points at when an
    earlier step found `ident` first (empty otherwise).
    """
    ident = _text(ident, "the id")
    aliased = [
        r[0]
        for r in store.conn.execute(
            "SELECT rec_id FROM record_aliases WHERE alias=?", (ident,)
        )
    ]
    # An annotation address (`DOC-0042/ANN-1`, `topic:<t>/ANN-3`, a
    # `<note_uid>/ANN-n` alias, or a legacy `ANN-0171`) resolves once, here,
    # to its internal id. A scoped address is authoritative (not found
    # raises); a legacy spelling falls through to the record steps when no
    # annotation row carries it. A bare local `ANN-1` needs a scope and is
    # refused at the end (ADDRESS_NEEDS_SCOPE). No alias rows are created.
    # Only a published annotation is a record (its `records` row comes with
    # publishing): a draft is not found here, by address or legacy id.
    from expnote.research import annotation_address

    try:
        parsed = annotation_address.parse_address(ident)
    except ResearchError:
        parsed = None
    if parsed is not None and parsed.scope_kind is not None:
        ann = annotation_address.resolve_annotation(store, ident, published=True)
        return dict(
            id=ann["id"],
            kind="annotation",
            via="address",
            title=None,
            table="records",
            shadowed=aliased,
        )
    if parsed is not None and parsed.legacy_id is not None:
        try:
            ann = annotation_address.resolve_annotation(
                store, ident, published=True
            )
        except ResearchError as error:
            if error.code != "ADDRESS_NOT_FOUND":
                raise
        else:
            return dict(
                id=ann["id"],
                kind="annotation",
                via="address",
                title=None,
                table="records",
                shadowed=aliased,
            )
    row = store.conn.execute(
        "SELECT rec_id, kind, title FROM records WHERE rec_id=?", (ident,)
    ).fetchone()
    via = "record"
    if row is None:
        for prefix, kind, table, column in UNRECORDED:
            if (
                ident.startswith(prefix)
                and store.conn.execute(
                    f"SELECT 1 FROM {table} WHERE {column}=?", (ident,)
                ).fetchone()
            ):
                return dict(
                    id=ident,
                    kind=kind,
                    via="table",
                    title=_object_title(store, kind, table, column, ident),
                    table=table,
                    shadowed=aliased,
                )
        row = store.conn.execute(
            "SELECT r.rec_id, r.kind, r.title FROM record_aliases a "
            "JOIN records r ON r.rec_id=a.rec_id WHERE a.alias=?",
            (ident,),
        ).fetchone()
        via = "alias"
    if row is None and (replaced := doc_ids.current_id(store.conn, ident)):
        row = store.conn.execute(
            "SELECT rec_id, kind, title FROM records WHERE rec_id=?", (replaced,)
        ).fetchone()
        # A plan page under its plan's id has no record of its own.
        row = row or store.conn.execute(
            "SELECT doc_id AS rec_id, 'document' AS kind, title "
            "FROM discussion_docs WHERE doc_id=?",
            (replaced,),
        ).fetchone()
    if row is None:
        legacy = _archived_id(store, ident)
        if legacy is not None:
            return legacy
        if (
            parsed is not None
            and parsed.scope_kind is None
            and parsed.legacy_id is None
            and parsed.local_no is not None
        ):
            # Bare local number with no scope: ADDRESS_NEEDS_SCOPE (3).
            annotation_address.resolve_annotation(store, ident)
        raise _not_found(f"no record, object or alias {ident}")
    _require_published_record(store, row["rec_id"], row["kind"])
    title = row["title"]
    if row["kind"] == "topic":
        title = _topic_row(store, row["rec_id"])["title"]
    elif row["kind"] == "document":
        title = store.conn.execute(
            "SELECT title FROM discussion_docs WHERE doc_id=?", (row["rec_id"],)
        ).fetchone()[0]
    return dict(
        id=row["rec_id"],
        kind=row["kind"],
        via=via,
        title=title,
        table="records",
        shadowed=[] if via == "alias" else aliased,
    )
