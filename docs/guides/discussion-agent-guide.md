# Discussion workflow: agent guide

For the agent that runs methodology discussions with the user through `expnote methodology`. `expnote discuss` is the same command group under another name: every `expnote discuss …` command line works unchanged, and the JSON envelope's `command` names the group you invoked (`methodology …` or `discuss …`). Every write previews by default (exit 4) and needs `--apply`; add `--json` when you parse output. Each error carries a `remediation` line: follow it. The methodology records (Rulings, Decisions, Questions, Findings, Risks, their sources and links) have their own commands: section (m).

**`--topic`.** Commands that act on a topic infer it when the project has one topic, when exactly one topic has an open round or pending items, or (for `publish`) from the document path. With several topics, pass `--topic <slug>` to `read`, `respond`, `relay`, `brief`, `turn check`, `round …`, `topic show`, `rulings`, `find`, `map`, `decision add|list`, `ruling add`. Commands that take an id (`decision answer|withdraw|rule|reopen DQ-…`) need no topic; `consensus` and `roadmap` are project-wide unless given `--topic`.

**Paths.** A relative document path (`publish` paths) is relative to the **topic folder**, wherever the shell is; an absolute path is used as given. Scratch files (`--from`, `--append`, respond/YAML files) are relative to the shell's current directory.

**Documents are not files.** A document's text, every version of it, is kept in the discussion store. Publishing (`doc new`, `doc publish`, `publish`) stores the body in `annotations.sqlite` (`doc_texts`) and creates no Markdown document file on disk — neither in the topic folder nor anywhere else. The SQLite store, the audit log `events.jsonl`, and derived metadata/export backups such as `ops/annotations/` update normally; readable Markdown files are written only when you explicitly run `doc export`, `methodology export`, or user-only `promote`. Each document still has a path in its topic folder (`file_key`, shown by `show`): it is a logical location where `doc export` writes the document when asked, and where an imported or existing file is tracked. A file there, or anywhere, is read only by the command you give it to; a file changed on disk does not become a version or a feedback item. Section (b2) lists the document commands.

**Where discussions live.** By default the topic folders sit under the project in the research folder (`vault`: a plain local Markdown folder; Obsidian is optional and no `.obsidian/` directory is required) at `<project>/discussions/<topic>/`. A topic path is a logical location for exports or for imported/existing files: provisioning a Git repository or a Markdown folder per topic is **not** required to publish, since publishing stores the text in the store. A project can instead keep them in an external discussions root, which is optional and can be any eligible directory — for example a private research repository:

```sh
expnote methodology root                                         # shows the root in use
expnote methodology root --set /abs/path/to/research/discussion --apply
expnote methodology root --set /abs/path/... --move --apply      # also moves existing topic folders
expnote methodology root --clear --move --apply                  # back to the default
```

The directory name is free. Each topic is a folder directly under the root, named as its topic id. `methodology import <root>/<folder>` adopts such a folder where it is (the dry run says `inPlace: true`); a folder from elsewhere is copied in; a symlinked folder is refused. Either way the documents' texts are stored, and the files in the topic folder then match them (`doc export` treats them as its own last export). Older folders next to adopted topics that were never imported are normal: expnote ignores them, and you may still read them as plain files.

**Topic ids.** A topic you create is named `YYYYMMDD_<slug>`: the date the topic opens, then the subject (`expnote methodology topic new 20261207_warmup-method --title "Warmup methodology" --apply`). The date must be a real calendar day; a missing date, a `-` instead of `_`, or an empty slug is refused (`USAGE_BAD_OPTION`, exit 2). Only creation is checked: existing and imported topic ids (`20261201_topic`, `placeholder_discussion_20260101`) stay readable, and `methodology import --topic <existing id>` keeps the folder's own name.

**Roles.** The research folder (`vault`) holds the user's own thinking and finished material; an external root, if one is set (any eligible directory, for example a git repository), is the workbench for everything made with agents; expnote is the tool between them. With an external root no methodology command writes into the research folder: rulings stay in the store and in the root's `_expnote/` records (`CONSENSUS.md`, `rulings.jsonl`), and only the user copies settled material into the research folder:

```sh
expnote methodology promote --round 4                 # dry run: lists the files and where they go
```

`promote` copies the main documents of a **closed** round (those named with `--doc` when it has several) to `<project>/discussions-settled/<topic>/` and refreshes `ROADMAP.md`, `CONSENSUS.md`, `DECISIONS.md` there, each with a header saying it is a copy; on a project adopted into the new model (section (o)) it copies them and `METHODOLOGY.md` (rendered as the export bundle renders it, section (p)), since those three old record files are archive. Applying it is the user's act only: `--apply` runs only in an interactive terminal after typing the topic id, or through "Promote to vault" in the Web UI. **Agents never promote and never ask a tool to do it for them**; tell the user a closed round can be promoted.

**Ids.** Rulings use the project's decision prefix (for example `TOY-DEC-0004`); `supersedes` takes such ids, or `#4`. Decisions are `DQ-0001`, feedback items `ANN-0001`, briefs `BR-0001`, glossary terms `TERM-0001`, roadmap subjects `L1`, coarse roadmap steps `R1`, topic map nodes `N1`.

**Annotation addresses.** The internal id (`ANN-0171`) is unchanged, but the name you write is the **address**: `DOC-0042/ANN-1` for an annotation on a document, `topic:<topic_id>/ANN-3` for one with no document (a round, map, decision-question or topic target). `ANN-1` after the slash is the per-scope **local number**; the bare legacy `ANN-0171` still resolves everywhere. A short `ANN-1` alone names a local number in some scope, so it needs a context: pass `--doc DOC-0042` (or `--doc topic:<topic_id>`) — without one it is refused with `ADDRESS_NEEDS_SCOPE` (exit 3; `details.candidates` lists the full addresses). Every ANN argument accepts an address, resolved once to the internal id: `status`, `methodology reply`, `link-decision`, `decide`, `ack`, `review confirm|flag` targets, the `respond` fields (`to`, `settle[].id`, `ack`, `relayed`, `basis`), and `methodology show DOC-0042/ANN-1` (or `show ANN-1 --doc DOC-0042`). In `--json`, annotation objects append `address`, `label` (short `ANN-1` inside its own document/topic, the full address elsewhere), `scope` (`{kind: "doc", id: "DOC-…"}` or `{kind: "topic", id: …}`), `localNo` and `legacyId`, in that order; `id` stays the internal id.

## Rules

1. **Write a document's text to a scratch file, then publish it.** The store holds the documents; a file you change in the topic folder changes nothing in them. Your in-tool paths:
   - new main document: `doc new --topic T --slug S --title "…" --from <file>` (section (b2)), with its supporting files as `--supplement FILE`;
   - change of a published document: write the full new text to a scratch file, then `doc publish DOC --from <file> --amend` or `--new-version` (the old form `publish <tracked path> --from <file>` takes the same flags). A document with a recorded version needs one of them (`VERSION_CHOICE_REQUIRED`, exit 2, names both commands). **Prefer `--amend` for a small fix or correction** (a typo, a wrong number, a broken link): it fixes the current version in place, its version number stays, and its annotations stay on it and follow the edit to where their passage is now. Use `--new-version` for a substantive rewrite: the annotations stay on the version they were written on. `doc edit`, `doc record`, `ev publish` and `res publish` take the same two flags;
   - correction note on a supplement: `publish <tracked path> --append <note file>`; on a main document it is refused (rule 6; `--allow-append` overrides);
   - answer to a comment: `respond` → `replies`;
   - comments the user wrote into a file with `by user:`: `doc import-comments DOC --from <file>`, when the user asks you to (section (b2)).
2. **Main documents and supplements.** A topic has these two and nothing else. A **main document** is what the user reads and annotates: a finding, a design, the state of the method. A **supplement** supports one: a literature reading, an independent check, a derivation, a sub-agent's findings; it is published with its main document (`--supplement`) as `DOC-0012/S01`. Before you make a main document, ask whether the user has to read it; if not, it is a supplement. Paths are `NN_slug.md` and `supplements/NN_slug.md` (older ones: `reports/NN_slug.md`); a document commissioned between two numbers is `NN-M_slug.md` (`17-1_x.md`); order 17 < 17-1 < 17-2 < 18. Cite them as `17-1 §2`. `--kind summary|report|note` of earlier versions is ignored with a warning (`DOC_KIND_RETIRED`).
3. **Author block** at the top of every document (Chinese or English labels): `Model/模型`, `Dispatcher/派发者`, `Date/日期`, `Status/状态`.
4. **Relayed words**: when the user says something in the terminal that matters (a comment, a ruling, an answer), record it verbatim (`relayed: [{quote: ...}]` in `respond`, or `relay --quote`). When the user says a round is done, close the round with those words (`round close --quote '<the user's words>'`, or `round: {close: true, quote: ...}` in `respond`; section (f)). It takes effect at once, marked as relayed by an agent (`relayed`). Never put words in the user's mouth. **Review by exception** (rule 12): it enters the user's review queue only when you say what your wording adds. A relayed ruling that supersedes a ruling the user typed always enters the queue and is flagged in the consensus record; if the user rejects it, the user's ruling is put back in force (as a reinstated copy that every link to the original follows).
5. **User words as a basis.** A ruling, a `settle` and a round close need words the user wrote (a round close takes them directly with `--quote` or `--choice`: section (f)). As a basis, accepted: `relayed[i]` (relayed in the same file) or the id of a relayed item (source `relayed`); a `by user:` comment (imported from a folder or with `doc import-comments`), or a direct-edit item the user marked "this edit is mine" in the Web UI (source `user-comment`); an item typed in the Web UI (source `user-ui`). Refused with `USER_WORDS_REQUIRED`: an unmarked direct-edit item (`assumed`, in stores that hold such items) until the user claims it, and your own items. A ruling you word from a user comment shows `comment`, one from relayed words `relayed`; with an `adds` note they show `comment-unreviewed` / `relayed-unreviewed` and wait in the queue until the user reviews them. A round close records its source (`closedBy`: `relayed`, `user-comment` or `user-ui`); a relayed close enters the review queue only when its relayed words carry `adds`. Open decisions of a closed round (topic and project-wide ones raised in it) stay open and are reported as carried.
6. **A round has any number of main documents; each is revised as new versions.** Do not add a second document that answers the comments on the first. Earlier comments stay with the earlier version; the latest is shown by default with links to older ones. To revise: `read` → `respond` (replies to the comments, `cursor` and `ack: upto`) → `doc publish <DOC> --from <new text> --new-version` (or `--amend` for a small fix of the current version, rule 1). `doc publish` (and `publish --from`) is refused with `FEEDBACK_UNREAD` while the document has unread feedback (`--force-unread` overrides) and with `DRAFTS_PENDING` while the user has a review in progress on it (section (b3)); `publish <main document> --append` is refused.
7. **Outline.** Before you write a main document, run `doc template`: it returns the outline (`markdown`), the notes on each section (`writing.template`) and the user's writing rules (`writing.rules`). The default outline is that of a study of one idea: Introduction → Preliminary → The Idea → Main Conclusion → Discussion and Future Work → Appendix → Changes, about 20,000 characters at most in the first five sections. The user edits it in Settings → Templates. It is a default: a document that does something else (a design record, the state of a method) may have another outline, and publishing does not check it. Headings name the subject of the section, as in a paper. Never use a reply to a comment as a heading ("2.5 Reply to ANN-0042"); replies go through `respond.replies`.
8. **Deciding where to ask**: ask in the terminal (question tool: 2-4 options, one may be "(Recommended)", free text always possible) when the user can answer right now, then record question and answer in one step (`decisions` entry with `answer.quote`). Register the decision in expnote (`decisions` entry without `answer`) when the answer depends on material the user has not read yet. Either way the record of what is decided and what is open is complete.
9. Sub-agents run `read` only; they never `ack` and never `respond`.
10. **Cursor**: `read --json` returns `data.cursor`, the highest user-activity number it delivered; `0` means nothing was pending. Put it in `respond` as `cursor: <n>` together with `ack: upto` to acknowledge everything delivered, including items you did not reply to (they stay open and visible in the Web UI and `read --all`). `cursor` is required only with `ack: upto`.
11. **Implicit rounds**: `respond`, `relay` and `decision add` open a terminal round when none is open; a later `publish` switches it to documents (`ROUND_MODE_SWITCHED`).
12. **Review by exception (`adds`).** Everything you record on the user's behalf is in force at once. Pass `adds` only when your wording adds something beyond the user's quoted words: a scope, a number, a reading of an ambiguous phrase, a consequence. Say in a few words what it adds (`adds: "applies it to every topic"`). With `adds` the item needs the user's review: it is listed by `review list` with its "agent added: …" note, and it is counted in every "to review" / "to confirm" number. Without `adds` it is shown with a quiet "relayed by an agent" mark and the user can still correct or reject it where it is shown. Accepted on `ruling add --adds`, `decision rule --adds`, `decision answer --adds`, `relay --adds`, and in `respond` as `adds:` on `rulings[]`, `relayed[]` and `decisions[].answer`. When in doubt, pass `adds`. Delegated confirmation (rule 13a) changes who confirms such an item, not what you record: pass `adds` exactly as you would with it off.
13. **Confirm for the user only on the user's explicit instruction.** `review confirm` records the same confirmation as the user's click, so run it only when the user told you to confirm (for example "yes, those are right, confirm them") and cite their words verbatim in `--authorized-by`. Confirm only the items the instruction covers; anything you are not sure about stays for the user. Never confirm on your own judgement, and never treat silence as consent.
13a. **Delegated confirmation is the user's standing permission.** A per-project setting, off by default. The user tells you to switch it: then run `review delegate --on` (or `--off`) with their words verbatim in `--authorized-by` (`USER_ONLY` without them); never switch it on your own judgement. While it is on, an item you record with `adds` does not enter the queue: it is recorded as confirmed for the user by the agent under that permission (review state `relayed-delegated` / `comment-delegated` for rulings, `relayed-delegated` for relayed answers and relayed round closes), with its `adds` note kept. It is not counted by `review list`, `read`'s `unconfirmed` and `unreviewedRulings`, the page's "to confirm" numbers or a brief's `toConfirm`; `review list --delegated` lists it, newest first. Two cases still enter the queue while it is on: a ruling that replaces a ruling the user typed, and an item you put there with `review flag`. Switching it on settles nothing already in the queue (an item in the queue stays there when you reword it with a new note); switching it off leaves what was confirmed under it as it is. `read --json` reports the setting as `reviewDelegation`; `relay` reports `confirmedForUser`, and `respond` lists such items under `written.confirmedForUser`. Tell the user which items were confirmed for them.
14. **A turn ends on the page: publish, respond with a brief and the decisions, then `turn check`.** The user reads the Web UI, not your terminal. Before you hand the turn back: publish every document you wrote (`doc new`, `doc publish`); put what you found this turn in `brief:` of your `respond` (or `methodology brief`), together with the decisions the user now has to take; reply under every decision the user answered with a question (or reopen it); then run `expnote methodology turn check` and fix what it reports (section (l)). Never ask a follow-up only in the terminal.

15. **The user's writing rules hold for all you write.** `inbox` (`writingRules`), `project brief`, `doc template` and every `new` command (`writing.rules`) return them; the last two also return the template's notes on how to write the page (`writing.template`), which the page itself leaves out. Read them before you write or revise. Only the user adds, edits or removes a rule (Web UI); a project starts with none. When a comment says how documents should be written in general, not only here, revise the passage and say in your reply that the comment can become a rule (**More → Make this a rule**). Writing rules are not working agreements (`WA-nnnn`).

## How `by user:` is read

The marker is `by user:` or `by user：` (any case, optional spaces). Lines inside fenced code are ignored. **Every line that holds a marker becomes exactly one `marked` item**; nothing is dropped. A marker with no text after it and nothing that belongs to it still becomes an item (its body is the marker line) and the command warns `EMPTY_USER_COMMENT` with file and line. Bodies keep the source text; runs of blank lines become one blank line.

- **Marker after other text on a line** (`… text。by user：question`): the comment is the rest of that line; in a table row the row's closing `|` is not part of it. The text before the marker is not part of the comment.
- **Marker at the start of a line** (alone or followed by text, after any `>` or list marker): the comment is the text after the marker and the lines that follow, blank-line-separated paragraphs, lists and fenced blocks included, up to the next heading of any level, the next marker line, a horizontal rule (`---`) or a line starting with an agent-reply signature. Inside a blockquote it also ends with the blockquote. A reply block **without** a configured signature does not end a comment.
- **Imported folders** follow these two rules as they stand.
- **`doc import-comments`** (a copy of a document with the user's comments added) compares the file with the document's current version and applies the two rules within the text the user added in one changed region (regions separated only by blank lines count as one). Only comments are imported: text added without a marker (before the first marker, or after a heading/rule/signature that ended a comment), the text before an end-of-line marker, rewrites and deletions are not, and are counted in `ignoredChanges` (warning `UNMARKED_CHANGES_IGNORED`).
- Anchor: for an imported folder, the marker line; for `doc import-comments`, the block of the current version the comment follows (`anchor.about`), with `commentLines` naming the comment's lines in the file.

### Agent-reply signatures

A signature is the start of the first line of an agent reply block, compared after removing leading blockquote markers (`>`), one list marker and spaces from both the setting and the line, so `> **Agent` and `**Agent` are the same value; case and the full-width colon are normalised. Defaults: `by agent:`, `agent reply:`, `reply by agent:`.

```sh
expnote methodology signatures                                       # shows the list and where it comes from
expnote methodology signatures --set '**Main session' --set '**(Main session' --apply
expnote methodology signatures --clear --apply                       # back to the profile or the defaults
```

The list is stored with the project's discussion data; a profile can also set it (section `discussions`, key `agent_signatures`, a list of strings), which applies when nothing is stored. **Configure the signatures before the first import of a folder that already contains agent replies**, then read the dry-run plan: every comment is listed with `extent` (first and last line) and `endedBy` (`heading`, `marker`, `rule`, `signature:<value>`, `blockquote end`, `end of file`); `data.signatures` counts lines matched and comments ended per signature. The dry run warns `POSSIBLE_AGENT_REPLY` when a comment's extent contains a later blockquote block that starts with bold text, and `SIGNATURE_UNUSED` when a configured signature matches nothing. With the defaults on such a folder, comments swallow the reply blocks that follow them.

## (a) Terminal-only round — 2 commands

```sh
expnote methodology read --json                 # note data.cursor, items, answeredDecisions
expnote methodology respond round.yaml --apply  # opens a terminal round if none is open; brief: inside
expnote methodology turn check                  # exit 0: the page is up to date
```

`read --json` also reports `openDecisions` (with `turn`), `latestBrief`, `reviewDelegation` (the delegated-confirmation setting, rule 13a), `unreviewedRulings` and `unconfirmed`: the user's review queue, the same items as `review list` (each `{target, id, kind, topic, statement, quote, adds, mergedRelay, mergedAnswer}`; flagged, in force, not yet reviewed), and the turn check's findings as warnings.

`respond` may reply to words relayed in the same file: `replies: [{to: relayed[0], body: …}]`.

## (b) Documents round — 3 commands

Sub-agents write their findings to scratch files; you bring them together in the main document, a scratch file as well (`doc template` gives the outline; it does not count as a round command), and publish theirs with it as supplements. Then:

```sh
expnote methodology read --json
expnote methodology doc new --topic T --slug waves --title "Wave schedule" --from /tmp/waves.md --supplement /tmp/alpha.md --supplement /tmp/beta.md --agent M --apply
expnote methodology respond round.yaml --apply
expnote methodology turn check
```

`publish <paths>` takes files written in the topic folder under their final names (`NN_slug.md`) and stores them as new main documents; it writes nothing. A path that is already a document is refused (`CONFLICT`): its new version comes from `doc publish DOC --from FILE`. A file written anywhere else is published with `doc new` (section (b2)), which picks the next number itself.

## (b2) Document commands

```sh
expnote methodology doc new --topic T --slug waves --title "Wave schedule" --from /tmp/waves.md --agent M --apply
expnote methodology doc publish DOC-0012 --from /tmp/waves-v2.md --amend|--new-version [--note "one line for the change record"] --agent M --apply
expnote methodology doc new --topic T --slug waves --title "Wave schedule" --from /tmp/waves.md --supplement /tmp/waves-evidence.md --supplements-manifest /tmp/waves-supplements.yaml --agent M --apply
expnote methodology doc publish DOC-0012 --from /tmp/waves-v2.md --supplement S01=/tmp/waves-evidence-v2.md --new-version --agent M --apply
expnote methodology doc supplement-add DOC-0012 --version 1 --supplement /tmp/waves-evidence.md --agent M --apply
expnote methodology doc supplement-move DOC-0014 --parent DOC-0012 [--release-number] --agent M [--apply --expected-plan-hash HASH]
expnote methodology doc show DOC-0012 [--version 2] [--lines 1:40]
expnote methodology doc show DOC-0012 --annotations [--all-versions] --json
expnote methodology doc versions DOC-0012
expnote methodology doc diff DOC-0012 [--from 1] [--to 2]
expnote methodology doc export DOC-0012 [--version 2] [--dest DIR|FILE] [--force] [--agent M] --apply
expnote methodology doc import-comments DOC-0012 --from <file the user annotated> --agent M --apply
expnote methodology doc write-revisions [--agent M] --apply
```

- **`doc new`** stores a new main document of the topic: the next free number, the path `NN_slug.md`, the round open now (opened as a documents round if needed) or `--round N`. The text must carry the author block (rule 3); `--title` is the document's title. Refused (`CONFLICT`) when a file is already at that path: pick another slug, or publish that file with `publish <path>`.
- **`doc publish`** stores the change of a document (the same as `publish <tracked path> --from <file>`), as you say: `--amend` fixes the current version in place, `--new-version` stores the next version; one of them is required once the document has a recorded version (rule 1). An amendment keeps the version number (`"version": {"seq": 3, "amendRev": 1}` in `--json`, then `amendRev` 2, 3… for later fixes), keeps its annotations, batches and supplements on that version, and is recorded as an insert-only amendment (`doc versions` lists it under the version as `amends`, with author and `--note`). Its dry run (no `--apply`) lists in `annotationsFollow` where each annotation of the version stands afterwards, with `quoteChange: {before, after}` when its quoted text changed and `passageRemoved: true` when the passage is gone. `--amend` with `--supplement` is refused: supplements change with a new version. An amendment after a batch or an annotation counts as a newer text for the `revised` outcome. `doc show --annotations` shows an annotation made on an earlier revision of the version (`anchorRev` below the version's `amendRev`) where its passage is now (`anchor.source`), with where it was made (`anchor.sourceAtAnchor`) and `quoteChange` or `passageRemoved`.
- **Amendments in what you read.** `read --json` shows an annotation of an amended version where its passage is now: its `anchor` lines are in the text `doc.sha256` names (the version's latest text), and the item carries `anchorRev` (the revision it was made on), `amendRev` (the version's) and `quoteChange` or `passageRemoved`. A source pinned to a version (`document` with `version`) reads `changed` after that version is amended: the pin names the version, but the check compares the text you cited, which the amendment changed in place; re-read it and `source refresh` when it still holds.
- **System writes amend.** These writes of a stored page's metadata amend its current version (its annotations stay current), each with its own audit record (`<op>.amend`): `ev label set`, `ev label commit`, frontmatter status writes (`plan advance|close`, `exec freeze|advance`, `res submit`) and `res review`. `plan reopen` makes a new version (it starts a new cycle). Publishing the current text again (`doc publish`, `publish`) is a no-op and needs no flag.
- **Supplements.** Explicitly declare the finished files that support the document. Do not scan a temporary directory for candidates. Each UTF-8 Markdown file (`.md` or `.markdown`) becomes a supplement with its own versions, authorship and annotations, stored under its parent (`DOC-0012/S01`) without a DOC number of its own. Standard author blocks and feedback checks apply. A failure rolls back the entire publication.
- Repeat `--supplement FILE` for new supplements. Use `--supplements-manifest PATH` to mix files with existing Methodology DOCs, including those in other topics. Relative file paths start at the manifest directory. For example, this manifest creates one supplement and pins another at v2.

  ```yaml
  supplements:
    - slot: S01
      title: Noise estimates
      file: noise.md
    - slot: S02
      doc: DOC-0039
      version: 2
  ```

- Cite a slot in the main text with `[[S01]]`, `[[S01#3.2]]` or `[[S01|display text]]`. A bound slot takes precedence over a note with the same name. Web URLs and API reads use the stored child id (`DOC-0012-S01`; an older supplement has a DOC number) and pinned version. In the CLI, read the slot with `doc show DOC-0012/S01 --version 1 --annotations` where 1 is the **parent** version. `DOC-0012/S01/ANN-1` identifies a local annotation on the pinned version. Use the child's own address for other versions.
- **Revisions.** Publishing the parent again inherits its exact pins. An unslotted file appends a new supplement. Use `--supplement S01=FILE` to revise one created for this parent. If it has advanced independently, review it first. A manifest entry with `slot`, `doc` and `version` changes a pin without editing the referenced document. Only supplements created for the parent can be revised through it.
- **`doc supplement-add DOC --version N`** appends declared supplements (`--supplement` / `--supplements-manifest`, same rules) to one named version of an existing document -- an old version included -- for material that was not declared when that version was published. `--version` is required; existing bindings on that version are **never overwritten** (a slot already bound there is refused), and appended items take fresh slots. Later versions are unchanged.
- **`doc supplement-move DOC --parent PARENT`** makes a document that was published on its own a supplement of another document of its topic: it takes the next slot of the parent's current version and the id `PARENT/S<nn>`, with its versions, annotations and attachments. A document that the parent already cites (`{doc, version}`) keeps the slot it has there. Stored references follow, and the old `DOC-` number keeps leading to it and is not used again. The dry run (exit 4) prints what changes, the texts that still name the old id (they are not changed) and a `planHash`; `--apply` needs `--expected-plan-hash`. `--release-number` gives the last number back to the next report instead, which then has the old id. Refused for a document that already belongs to a main document as a supplement or has supplements, and for a parent in another topic or that is itself a supplement.
- `--from` is a regular UTF-8 file anywhere (`-` reads standard input); a directory, FIFO or device is `USAGE_NOT_A_FILE`, other bytes `USAGE_NOT_UTF8` (exit 2). `doc new`, `doc publish`, `doc edit` and `doc import-comments` name you with `--agent` (section (m)) and preview without `--apply` (exit 4, `"applied": false`).
- **`doc show`** prints a version with line numbers (the same as `show DOC`). With `--annotations` it returns the one-command annotated payload: the numbered `text` slice and the raw `markdown`, `topicId`, `versions`, the published `annotations` of the shown version (parsed `anchor` objects with the resolved `source` line bounds, offsets and the ordered `replies`; each annotation also carries `address`, `label`, `scope`, `localNo`, `legacyId`), `carriedOpen` (older open published annotations), `asks` (every non-archived question asked while reading on the shown version, whatever its status -- never among `annotations`, `carriedOpen` or a batch's annotation list; another version's asks need `--all-versions`), `pendingDrafts` (metadata only; draft bodies are never included), the complete `batches` view of every referenced batch (open, delivered and record-only alike) and the section-anchored `records` citing this version. `--all-versions` (which needs `--annotations`) also returns settled annotations of older versions. `show DOC --annotations [--all-versions]` is the same command. Without `--annotations` the plain numbered-text output is unchanged. **`doc versions`** and **`doc diff`** are aliases of the root `methodology versions` / `methodology diff` commands. The built-in equivalent of this guide is `expnote guide methodology [--json]`.
- **Supplement metadata.** `doc show --annotations` lists `supplements` and `supplementParents` with the slot, address, pinned DOC and version, title and ownership. Read the related bodies on demand. The full Methodology export bundle preserves these associations and their document versions.
- **`doc show` / `doc versions` / `doc diff` on Overview documents**: a plan, evidence, result or analysis page may be named by its own id (`PLAN-900A`, `EV-PLAN-900A-1`), a `DOC-…` number it had before `expnote project ids` (while no other document has that number), or its path, registered or not. An unregistered Overview document has no versions and no annotations yet; `doc record` (below) registers it. Reading never records a version and never writes.
- **Attachments**: `doc new`, `doc publish`, supplements and `doc edit --from` attach every embedded image that is found next to the text file, in the project's images folder or in the index (`attachments` in the result; the warning `IMAGE_UNRESOLVED` names the ones not found). To replace a figure, put the new file next to the text file or name it with `attach add`: a changed file elsewhere only gives the warning `ATTACHMENT_KEPT`. `expnote attach add <ref> <file>… [--name N] [--role figure|script|data|other] --agent M --apply` attaches other files, such as the script behind a figure; `attach list|export|remove <ref>` read and change the list. An embedded image shows the page's attachment for the version shown, else the figure kept at registration, else the indexed file.
- **Image captions**: write a figure's caption in the image, `![[fig.png|caption]]` (`|caption|600` also sets the width), or on the line right under it, without a blank line between. It is then shown as a caption; after a blank line it is body text.
- **A project can leave its vault.** `expnote project show ID --json` has `detached: true` and `absContentRoot` when expnote keeps the project's files itself (`expnote project detach`). Its `@vault/…` keys and note links work as before; put figures where `absImagesDir` says, and write nothing in the user's vault. `project detach --apply` and deleting the old folder are for the user to decide: run the dry run and `expnote project verify-vault ID --from FOLDER` (read-only, exit 0 only when every file is held), and report what they list.
- **Cursors name their kind**: `inbox` returns `cursor` with `cursorKind: "user-words"` (pass it back as `--since`); `read` returns `cursor` with `cursorKind: "topic-activity"` (put it in `respond` as `cursor:` with `ack: upto`).
- **`doc export`** writes a version (default: the current one) to the document's own path in its topic folder, or to `--dest` (a file, or a directory for the document's file name). expnote remembers what it last wrote at the document's own path; when the file there was changed since, the export is refused with `EXPORT_DIVERGED` (exit 5), and so is one over any different file at `--dest`. If the user wrote comments into that file, import them first; `--force` then overwrites. A `--dest` inside the project's state directory (the store, its backups, `revisions/`) is refused (`USAGE_PATH_PROTECTED`, exit 2) also with `--force`, and one at another document's own path is refused (`EXPORT_OTHER_DOCUMENT`, exit 5) unless `--force`. A document published over a file that was there already has no recorded export, so exporting over that file is `EXPORT_DIVERGED` unless the file holds the document's text. `--agent M` is optional; it names you in the audit line. Without `--apply` it reports what it would write (exit 4 when the file would change).
- **`doc import-comments`** takes the user's `by user:` comments from a file (a copy of the document the user annotated) onto the document's current version, as described in "How `by user:` is read" (attribution `marked`). Run it when the user asks you to. A comment already imported onto the current version (the same text after the same block) is not added again (`alreadyImported`), so a file imported again, or a later copy with more comments, adds only the new ones.
- **`doc write-revisions`** writes `revisions/<sha256>.md` in the project's data folder for every stored text that has none (a file there is never replaced; one that appeared since the plan must hold the stored text, else `REVISION_INVALID`, exit 6, after the others are written). `--agent M` is optional and goes to the audit line. Code that reads document versions only from those files then reads every version: run it before going back to such code.

## (b2a) Overview documents: record, edit and annotate

Overview documents are the plan, exec-plan, evidence/appendix, result and analysis pages (vault notes in a vault project; SQLite-carried documents in a standalone project) — not discussion documents. They are versioned and annotatable, but only on write: reading one never records a version.

```sh
expnote methodology doc show PLAN-900A --annotations --json   # the agent read path (address fields included)
expnote methodology doc record PLAN-900A [--amend|--new-version] --apply   # register + record the current body version (dry-run default, exit 4)
expnote methodology doc annotate PLAN-900A --body-file note.md --anchor-json '{"exact": "...", "sectionPath": ["1. Setup"], "targetKind": "text"}' --expected-sha <sha256> --apply
expnote methodology doc edit DOC-0009 --from body.md --expected-sha256 <sha256> --amend|--new-version --note "..." --agent M --apply
```

- **`doc record <ref>`** registers the document when needed and records its current body as a version. A body that is already recorded returns that version (`created: false`); running it again changes nothing. A changed body of a document with a recorded version needs `--amend` (record it as a fix of the current version) or `--new-version`. Without `--apply` it is a dry run (exit 4).
- **`doc annotate <ref> --body-file F --anchor-json J --expected-sha S [--kind comment|agent_question] [--intent question|revision|research|comment] [--as user|agent --model M] --apply`** publishes one annotation on the current body (publish-on-save: there are no drafts, no batches and no agent delivery for Overview annotations, and creating one records the current body version when it is not recorded yet). `--expected-sha` is the `sha256` from `doc show --annotations --json`; a body changed since you read it is a `CONFLICT` (exit 5) and nothing is written. The annotation takes the next doc-scoped local number, so its address is `<DOC-id>/ANN-n`. `--body-file -` reads stdin.
- **`doc edit <ref> --from F --expected-sha256 S --amend|--new-version [--note TEXT] --agent M --apply`** replaces the body (frontmatter excluded and kept byte for byte) of a SQLite-carried Overview document — a PLAN, an exec-plan, a result or an Analysis — through the same path as the Web editor: with `--amend` as a fix of the current version (its number and annotations stay; prefer it for small fixes), with `--new-version` as the next version with `source: edit`. A document with a recorded version needs one of the two (`VERSION_CHOICE_REQUIRED`). `--expected-sha256` is the `sha256` field of `doc show <ref> --json`; a stale value is `CONFLICT` (exit 5), and `--agent` is required. Without `--apply` it previews (exit 4, `"applied": false`). It obeys the same switches and locks as the Web editor: a `plan` (including an exec-plan) or `result` is editable only while `draft` (a submitted, approved or closed plan, a frozen exec-plan and a confirmed result are `DOC_LOCKED` with `status_not_draft`; an approved plan is changed with `plan revise`, below), `evidence` editing is off by default (`EDIT_DISABLED`; the user may switch it on), an `analysis` is editable unless `frozen`, and a file-carried document is locked. In a standalone project, use this command to write the body of a PLAN, an exec-plan or an Analysis; do not look for a file to edit. EV and appendix bodies are published with `ev publish`, and RES bodies with `res publish`. `doc publish` refuses Overview documents (`USAGE_BAD_VALUE`, exit 2) and names the command to use instead.
- **What the user wants (`intent`).** The annotation window of an Overview or Runs document has **Ask now** and **Save note** with a note type, so an annotation says what to do with it. Both reach you at once: there is no **Review complete** here. `intent` and `ask` are in `doc show <ref> --annotations --json`, in `inbox` `documentAnnotations` and in `doc inbox` (`doc annotate --intent` sets the same):
  - `question` (**Ask now**; `ask: true`): answer it with `reply`. Do not change the document.
  - `revision` (note type **Revision**): revise the document with `doc edit` (re-read `doc show <ref> --json` first: `--expected-sha256` must be the current `sha256`; `--amend` for a small fix, `--new-version` for a rewrite), then `reply` saying what changed. EV, appendix and RES bodies are published with `ev publish` / `res publish` instead. If the document is locked or editing is off, `reply` saying so and do not work around it.
  - `research` (**Research**): look into it, then `reply` with what you found, or where the report is. Do not change the document.
  - `comment` (**Feedback**, and any annotation sent without an intent): take it into account and `reply`; revise the document only if it asks for that.
  - `category: note` (**Note only**): the user's own record. It is `settled` from the start, is in no inbox and asks nothing of you; you see it only when you read the document's annotations.

  A plain `reply` to any of the four intents marks it `answered` and takes it off your list until the user replies again. An Overview question is listed under `documentAnnotations` only, not under the inbox's methodology `asks`.
- Reply, status and edits on an Overview annotation work like methodology annotations (by address or legacy id). **`decide` is refused** on Overview annotations. `doc record` and `doc annotate` keep working on an adopted project: Overview documents are not methodology rounds, and their annotations never enter a round, batch, ruling, decision, settlement or export. They reach you only through `inbox` (`documentAnnotations`: each item has `address`, `docRef`, `versionSeq`, `status`, `awaiting`, `body` and, for a project item, the `reply` command) and `doc inbox` (below).
- `methodology promote --apply` is unchanged: it remains the user's act (interactive terminal or Web UI only); agents never run it.
- **`expnote doc inbox [--workspace WS] [--project P] [--json]`** (standalone, read-only) lists the user's open annotations on Runs documents of this workspace, with `--project` also on that project's plan, evidence, result and analysis documents. An item has `source` (`workspace` or `project`), `address`, `docId`, `docKind`, `docTitle`, `versionSeq`, `status`, `awaiting` (`agent` when it waits for you), `createdAt`, `preview` and `body`. Runs-document annotations are stored in the workspace's `annotations.sqlite`; read the document with `expnote doc show`. Answer a `workspace` item with **`expnote doc reply ANN-… --body TEXT [--workspace WS] [--status answered|open|dismissed] --apply`** (preview by default, exit 4; the reply is recorded as `author_type` agent and audited in `events.jsonl`; it is refused for a linked workspace, for an annotation of a deleted document and when the user switched annotations off for Runs documents), and a `project` item with the project `reply` command it carries. `doc inbox` never writes and never upgrades a workspace database: an unreadable or not yet upgraded workspace is skipped with a `WORKSPACE_UNREADABLE` warning, and annotations of deleted documents are not listed.
- **Edit and annotation switches are the user's.** Which documents can be annotated and which can be edited in the Web UI is `expnote project doc-caps show` (kinds `plan`, `evidence`, `result`, `analysis`, `runs_doc`; the layers are the project, the user's global file and the built-in default). `project doc-caps set --apply` is the user's act: it needs an interactive terminal and the kind typed back, and from an agent it is `USER_ONLY` (exit 5). **Never run it, and never work around that check.** When a user's annotation or edit is refused (`ANNOTATE_DISABLED`, `EDIT_DISABLED`, `DOC_LOCKED`, `READONLY_WORKSPACE`; HTTP 403), tell the user which switch or lock applies. The user may edit the body of a plan, result, analysis or Runs document in the Web UI when `edit` is on, and an agent may edit a SQLite-carried Overview document with `methodology doc edit` under the same switches and locks: that writes a new version with `source: edit`, so re-read the document (`doc show --annotations`) before you annotate or edit it again.

## (b2b) Threads with several agents

One passage of one version carries one flat thread: the annotation and its replies, from the user and from several agents. This applies to methodology, Overview and Runs documents.

- **Say which program you are.** `--agent` / `--model` name the model. `--product <slug>` names the agent program (`claude-code`, `codex`, `gemini-cli`, `github-copilot`, `pi`, `cursor`, `opencode`, `kiro`, `antigravity`, or any lowercase `[a-z0-9-]+` slug). It defaults to `$EXPNOTE_AGENT_PRODUCT`, then to what the environment shows (`CLAUDECODE=1` is Claude Code, `GEMINI_CLI=1` is Gemini CLI), else none. Set `EXPNOTE_AGENT_PRODUCT` yourself when your program is neither, or when it runs inside one of them. `methodology reply`, `respond`, `doc annotate` and `expnote doc annotate` / `doc reply` record it.
- **Two agents of one program need a name each.** `@claude-code` written by `claude-code` names its own writer and asks nobody (the command warns `MENTIONS_ITSELF`). Give the second agent a name after the slug: it runs with `--product claude-code-reviewer` (or sets `EXPNOTE_AGENT_PRODUCT`), on `inbox` too, and is mentioned as `@claude-code-reviewer`, from the first message on. The two are separate agents: each has its own turn and inbox, and `@claude-code` does not reach the reviewer.
- **`author`.** Every annotation and reply in `--json` and in the page payloads has `author`: `{type, id, product, productName, productInferred, model}`. A row written before products were recorded gets a product guessed from its model name (`claude*`, `gemini*`, `gpt*` / `o<n>` / `codex*`, `deepseek*`), marked `productInferred: true`: it is a best guess.
- **Mentions.** `@slug` in a message mentions that product: a known one, a named agent of a known one (`@claude-code-reviewer`), or one already in the thread. Case does not matter; `@` inside a code span, a fenced block or an email address mentions nobody.
- **Whose turn (`awaitingAgents`).** A user message asks the products it mentions, else every product that has written in the thread, else any agent (`["*"]`). Each agent keeps its own turn: your reply ends yours, not the others'. A reply that records no product ends every turn. An agent's `@codex` adds Codex. `[]` means no agent owes a message. `awaiting` (`user` / `agent`) is unchanged and still says who owes the next move on the request itself.
- **Your inbox.** With `--product` (or the default above), `methodology inbox` lists in `asks`, `reviewInProgress`, `agentThreads` and `documentAnnotations`, and `expnote doc inbox` lists, only the threads awaiting you or `*`. `batches`, `uninstructed` and `followUps` are work items and are not filtered. Without a product the lists are as before; every item carries `awaitingAgents`.
- **As a reviewer, reply in the thread.** Say what you think; do not revise the document unless a batch handed it to you or the user sent a **Revision** note. A reply in a thread an agent opened, or on a saved annotation before **Review complete**, is discussion: it records no outcome (`--outcome` is refused: `AGENT_THREAD_NO_OUTCOME`, `REVIEW_NOT_COMPLETE`) and settles nothing. You cannot settle a thread an agent opened (`SETTLE_NEEDS_USER_BASIS`); the user does.
- **Open a thread.** `methodology doc annotate <doc> --as agent --model M --body-file F --anchor-json J --expected-sha S --apply` publishes one at once on a methodology or Overview document; on a Runs document use `expnote doc annotate <doc id> --body TEXT --anchor-json J [--expected-sha S] --agent M --apply` (the preview prints `sha256`). Such a thread waits for the user and is unread until they open it. To ask another agent, mention it: the thread is then in that agent's inbox, under `agentThreads` for a methodology document and `documentAnnotations` for an Overview or Runs document. Its reply ends its turn; it mentions you to hand the thread back.

## (b3) Batches of the user's annotations

**Discuss now, revise on the signal.** An annotation is visible to you as soon as
the user saves it. `inbox` lists the saved, not yet sent ones under
`reviewInProgress` (`addr`, `docRef`, `version`, `category`, `intent`, `body`,
`anchor` with its `source` lines, `awaiting`, `replies`, and the `reply`
command). You may read them and `reply` in their threads to discuss, but **do not
revise the document for them** until they arrive in a batch: the user is still
reviewing, and may edit or delete an item you have not answered. A reply to such
an item delivers nothing (it records no outcome and moves no status), `--status`
and `--outcome` are refused (`REVIEW_NOT_COMPLETE`), `turn check` does not ask
you to reply to it, and a new version of the document is refused with
`DRAFTS_PENDING` while any is waiting (notes and asks do not count). The user's
**Review complete** puts the items they tick into a batch with their request;
the rest stay as they are. An item you replied to earlier is delivered like any
other. A `note` is the user's own record: it is settled on save.

Each annotation the user writes on the page carries a **category** that says what it asks of you (`category` in every annotation payload — `doc show --annotations`, `inbox`, `show ANN…`):

| Category | What it asks | Batch option | What closes it |
| --- | --- | --- | --- |
| `read` (default) | read it; the body is for you to know | `category:read` | `batch deliver BAT --ack --note "…"`, or a reply on every annotation settling it |
| `dispatch` | do the work its body describes | `category:dispatch` | a delivery: a version, a new document, or records |
| `revise` | revise the document it is on | `category:revise` | a new version of that document (`doc publish --for-batch`) |
| `note` | nothing; it is the user's own note | `category:note` | nothing: it is settled on save |

The category keys are reserved and fixed in code, and so is the publish request; the dialog's editable options (`rewrite`, `research`, `free`, `record-only`) serve batches published with them and can never change what a category or a request authorizes, and the legacy entry points (`batch instruct`, the `{action, shownActions}` publish and `batch-actions set`) refuse a reserved key (`category:*`, `request:send`) as an unknown action. A batch published before categories existed has `category: null` and shows the option's saved label.

**Review complete (the request).** The page sends
`POST …/docs/{id}/review` with `{versionSeq, request: {rewrite, research, note},
counts: {send: n, notes: m}, selection: [{id, expectedVersion, …}]}`. The ticked
annotations (legacy drafts included) become **one** published batch whose
instruction is the reserved `request:send` action: its `request` is the dialog's
request (the note trimmed), its `category` is null, and it accepts **any**
delivery, so you close it with whichever of the four fits — a new version of the
document (`rewrite`), a new document of the topic (`research`), records, or an
acknowledgement (neither box ticked means "just read these"). Ticked legacy
`note` drafts become a separate batch, closed at once as the user's notes. With
only notes, a request that asks for something is refused (`USAGE_BAD_OPTION`,
422). The response is `{batches: [...], settled: [...]}`; counts that no longer
match the selection are `BATCH_DRAFTS_CHANGED` and an item that changed or was
already sent is `BATCH_SELECTION_CHANGED` (exit 5), so you tell the user to
reload. The page stores the click as the user's words (`kind='page'`), e.g.
`Publish 3 annotations: rewrite + research; note: …`. The older
`POST …/batches/{id}/publish` payloads still work for legacy draft batches.

**Per-item delivery (newer selected batches).** A batch published with `request.perItem: true` carries each annotation's `intent` (`comment`, `question`, `revision`, `research`; shown in `inbox`/`doc show --annotations` alongside its recorded `outcomes`) and is delivered **per annotation**: give one outcome per annotation with `--outcome <addr>=<kind>` (repeatable; `--outcome-note <addr>=<text>` per note, or `--outcomes-file` with a JSON list of `{annotation, kind?, note?, target?}`) on `batch deliver` and on `doc publish|new --for-batch`; the note defaults to `--note` -- except for a question's answer (below). A bulk delivery over such a batch -- an `--ack`, records or a document without outcomes -- is refused (`BATCH_PER_ITEM_REQUIRED`, exit 5), and an outcome list that skips an annotation is `BATCH_OUTCOMES_INCOMPLETE`. The kind must fulfil the intent (`OUTCOME_KIND_MISMATCH` otherwise): `ack` fulfils a `comment` (it was read), `answered` a `question`, `revised` a `revision` (its target is the delivered version), `researched` a `research` (its target is the report, record or plan). A bare `linked` fulfils only a comment: it is not an answer to a question and not a research result. **Agent delivery and user resolution are separate:** a fulfilling outcome marks its annotation `answered` (delivered, not settled) -- the delivery itself never settles it, and nobody has to act: the user may follow up or settle it. `batch_view.progress` counts `delivered` vs `userResolved` (with `pendingUserConfirmation`: delivered, not settled); an `answered` item never reappears in `followUps`. As optional housekeeping you may settle a delivered item with `methodology confirm-delivered <addr> --agent M --apply` (preview by default): it requires `answered` with a fulfilling outcome since the user's last word on the item, writes no second reply, and settles it as `status_by: agent` on that recorded outcome (`evidence` in the result; counted in `agentResolved` separately from `userResolved`). Undelivered, `needs_review`, evidence-free or followed-up items are refused (`NOT_PENDING_CONFIRMATION`, exit 5) -- confirming never skips a delivery or an unresolved follow-up, and a user follow-up requeues the item even after agent confirmation. A question's `answered` needs answer text of its own -- an individual `--outcome-note <addr>=<the answer>` or an existing agent reply; the bulk `--ack --note` (or a derived kind) answering it is refused (`OUTCOME_ANSWER_REQUIRED`). What you cannot do is recorded `needs_review` with the reason: the batch still closes, that annotation stays open, and it reappears in `inbox` under `followUps` for the user's decision -- as does any annotation the user follows up on after your delivery (it requeues: status open again in `followUps` on a closed batch, or back on the still-open batch; the printed per-annotation `reply` command answers it). An item you already delivered incrementally with `reply` needs no second outcome when you later deliver the batch: naming it again is accepted without duplicating its evidence, and once every remaining item is so delivered, a plain delivery closes the batch. Older batches without `perItem` deliver exactly as before (they settle on delivery) and record no outcomes, so their history reads as the batch record alone. `respond` cannot deliver a per-item batch; use the CLI.

**Ask now.** While reading, the user can select text and ask a question that
reaches you at once: `POST …/docs/{id}/asks` with `{expectedSha256, anchor,
body}` (and, when the page knows it, `versionSeq`: the stored version the user
asked on, which is how the same text stored twice -- v1 A, v2 B, v3 A -- keeps
the question on the version it was written on; a number that is not a stored
version of that text is `CONFLICT`) publishes one annotation with `ask: true`
(kind `comment`, status `open`, no batch, `author_type: user`). It is allowed on
any version the page can annotate, an older one included. It is not part of any
batch and never appears in `pendingDrafts`, `annotations`, `carriedOpen` or a
batch's annotation list: `inbox` lists the open ones under `asks` and `doc show
--annotations` puts every non-archived ask on the shown version there too,
whatever its status (other versions only with `--all-versions`). Answer it with
`methodology reply` (an ask defaults to `--status answered`): the reply takes it
out of `asks`, which lists only the ones awaiting you, until the user replies
again; the user may settle or reopen it on the page, and you may settle an
answered ask yourself with `methodology confirm-delivered <addr> --agent M
--apply` on the reply's recorded outcome (see "Per-item delivery" above).

The reader can recall an unanswered Ask Now to a draft on its original
document version. The address stays the same. If an ask disappears from
`inbox` or a reply conflicts, check the thread again before replying.
Leave recalled drafts for the reader to edit or publish. A recall cannot
undo someone having already seen the question. Reading an answer clears
the ordinary Ask Now reminder and leaves the thread available for follow-up.
It does not record an explicit resolution.

```sh
expnote methodology inbox [--since <cursor>] [--full] --json
expnote methodology doc publish DOC --from <file> --for-batch BAT-0007 --agent M --apply
expnote methodology doc new --topic T --slug S --title "…" --from <file> --for-batch BAT-0007 --agent M --apply
expnote methodology batch deliver BAT-0007 --records DSN-0012 [--records …] --note "one line: what was done" --agent M --apply
expnote methodology batch deliver BAT-0007 --ack --note "one line: what was read" --agent M --apply
expnote methodology batch deliver BAT-0007 --ack --outcome DOC-0042/ANN-1=ack --outcome DOC-0042/ANN-2=answered --agent M --apply   # per-item batch
expnote methodology reply DOC-0042/ANN-1 --body-file reply.md [--status answered|settled] --agent M --apply
expnote methodology confirm-delivered DOC-0042/ANN-1 --agent M --apply
expnote methodology batch instruct BAT-0007 --action K [--instruction T] (--quote Q | --choice J) --agent M --apply
expnote methodology batch-actions list [--all]
expnote methodology batch-actions set KEY [--label L] [--delivers version|document|any|none|ack] [--needs-text|--no-needs-text] [--ordinal N] [--enable|--disable] (--quote Q | --choice J) --agent M --apply
```

- The user publishes a batch of annotations on the page with the request, with one option of the older publish dialog (`batch-actions list`; the initial ones are `rewrite`: a new version of the document, `research`: a new document of the topic, `free`: the user's own instruction, delivered as a version, a document or records, `record-only`: kept as the user's notes), or -- from an older page -- by category. Each category and the request have their own fixed action, stored under a reserved key the dialog never lists; the option rows remain for batches published with them. The option and any text the user typed are the user's words. `record-only` closes at once and never waits for you.
- **`inbox`** (read only; `--json` gives the slim shape, `--full` every field) lists `asks` (the user's questions waiting for you, asked while reading: `{addr, doc, version, section, lines, quote, body, replies}` with `replies` as `[{by, at, body}]`), `batches` (each open instruction as `{batch, doc, version, topic, request, action, annotations, close}`, plus `instruction` when the user wrote one -- a legacy `free` option -- and `asks: {count, show}` on a request to rewrite: `request` is `{rewrite, research, note}` for a request batch, null otherwise; `action` is the category (`read`, `dispatch`, `revise`) or the option's saved label for a legacy batch; `annotations` are `{addr, section, lines, quote, body}`; `close` is the exact command(s) that close it, `--project <id>`, `--agent <model>` and `--apply` included, so filling the placeholders and running one delivers on that project even when another is active; the `asks` the rewrite hint counts are exactly the ones `show` lists, so read them before rewriting), `uninstructed` (the same slim shape with `request: null`: published without an instruction after `instructionsSince`, by a page without the dialog -- ask the user, then `batch instruct`), `answers` (the user's words recorded after `--since`, with the acts that cite them; a `migrated` standing a load wrote is not the user's words and is not listed; `cursor` is the value to pass next time; in text mode as well as `--json` each answer is listed under the `answers: N; cursor ...` summary with the record it acts on, the selected option and the user's typed sentence (`quote`)), `followUps` (closed batches whose annotations are open again -- a `needs_review` item or a user's follow-up: each annotation carries its `status`, `intent`, `outcomes` and the `reply` command that answers it) and `review` (records under review). The words, archive marks, sha256 and anchor match/excerpt noise are only in `--full`.
- **Deliver** what the request, the category or the option asks for: `doc publish --for-batch` (a new version of the batch's document; a `request`, `free` and `dispatch` also take a version of another document of the topic), `doc new --for-batch` (a new document of the batch's topic), `batch deliver --records` (a `request`, `free` and `dispatch` only: Rulings, Decisions, Questions, Findings or Risks an agent made or changed after the batch was published, and `--note`; the user's own acts on a record, such as an answer, are not a delivery), `batch deliver --ack --note` (a `request` with neither box ticked, or `read`: the annotations were read). A `request` batch closes on **any** of the four and takes `--note` with each; a category batch on the one above. A delivery of another kind is `BATCH_DELIVERY_MISMATCH` (exit 5); a closed batch `BATCH_CLOSED`; a batch without an instruction `BATCH_UNINSTRUCTED`, or `BATCH_HISTORICAL` when it was published before the dialog existed. The delivery closes the batch and settles its open annotations (archived ones are not changed) -- on a legacy batch; on a per-item batch a fulfilling outcome instead marks its annotation `answered`, delivered and not settled (see "Per-item delivery" above), and the result's `delivered`/`pendingUserConfirmation` (with `batch.progress`) say so. With `--for-batch`, the batch's own annotations do not count as unread feedback for `doc publish`. `--note` is your text and is stored as yours. `respond` takes the same deliveries under `deliver`: `{batch, doc, version, note}`, `{batch, records, note}` and `{batch, ack: true, note}` (`respond` file reference) -- but a per-item batch is delivered with the CLI's `--outcome` options only (see "Per-item delivery" above).
- **`methodology reply DOC-0042/ANN-1 --body-file F`** answers one published annotation with Markdown (and LaTeX); the reply is append-only (it never changes the annotation's text) and the page renders it (`bodyHtml`). Without `--status` an **ask** (`ask: true`) is answered, so it leaves `asks`; `--status answered` moves the annotation to answered; `--status settled` settles it, and settling an agent's own act needs a basis, so it settles on the user's annotation itself (`SETTLE_NEEDS_USER_BASIS` when the annotation was written by an agent, where answering is the reply). When every annotation of a `read` batch is settled by replies, the batch closes (`closedBatchIds`). Every reply records an outcome (`outcome` in the result, `{seq, kind, note, target, actor, createdAt}` read back in `inbox`/`doc show --annotations`): `answered` by default, the fulfilling kind when it fulfils the intent. `--outcome <kind>` overrides it, with `--outcome-doc DOC --outcome-version N`, `--outcome-record ID`, `--outcome-plan ID` or `--outcome-section <heading>` naming its target; fulfilling a `revision`/`research` annotation needs `revised`/`researched` with its target -- a `revised` target must be a newer version of the annotated document itself, targets must exist, and a bare `linked` never fulfils a question or research (a read-confirmation cannot fulfil one either) -- and `--outcome needs_review` without `--status` records why it cannot be done, leaving the annotation open. On a workflow-v2 annotation (explicit intent or per-item batch) a fulfilling reply is incremental progress: it marks the annotation `answered`, delivered and not settled (`pendingUserConfirmation: true`), however `--status` was asked (the reply itself never settles it), and a later batch delivery closes the batch without duplicating that evidence; the user's follow-up requeues it for you. To settle an already-delivered workflow-v2 item without writing a duplicate reply (optional), confirm it separately with `methodology confirm-delivered` (above). Legacy annotations still settle on `--status settled`. Preview by default (exit 4); `--agent M` names you in the audit line.
- **`batch instruct`** records the user's instruction for an uninstructed batch, on the user's words: a choice names the batch and its picked option stands for the act `--action`. For an option that takes text (`free`) the instruction is the quote, or with `--choice` the `--instruction` text that is the whole description the picked option showed; its label or action key is not an instruction, and an option shown without a description has none to relay (`CHOICE_TEXT_MISMATCH` otherwise: relay the user's own sentence with `--quote`); never your wording.
- **`batch-actions set`** changes the dialog's options on the user's words (a choice names the key, shows a new label whole and stands for the act `set`). Options are disabled, not removed; what an option delivers stays once a batch used it (`BATCH_ACTION_IN_USE`); one option stays enabled.

## (c) Relaying terminal words

In `respond`: `relayed: [{quote: "<verbatim>", about: "20 §3"}]` (cite it as `relayed[0]`). Alone: `expnote methodology relay --quote '<verbatim>' --about "20 §3" --apply` (single quotes in the shell so `$` survives).

## (d) Decisions for the user

```yaml
decisions:
  - question: "How should responses be grouped in the archive?"
    summary: "Archive grouping"   # one line, at most 120 characters, listed in Undecided
    link: "20 §Results"        # the document section that explains the decision
    options:                   # 2 to 4; at most one recommended; free text is always allowed
      - {label: "Per wave", description: "simple, coarse"}
      - {label: "Per respondent", description: "stable, needs a lookup table", recommended: true}
  - question: "Store dates as ISO strings?"   # asked and answered in the terminal: recorded in one step
    options:
      - {label: "Yes", description: "sortable"}
      - {label: "No", description: "compact"}
    answer: {option: "No", quote: "no, a plain year is enough"}
  - question: "Keep one config format for all topics?"
    project: true              # project-wide, still bound to the round it was raised in
    options: [{label: "YAML", description: "as now"}, {label: "TOML", description: "stricter"}]
```

**Where the user reads and answers.** The topic page's Undecided panel only lists: one row per open decision with its id, its `summary` (the question's first line when there is none) and a link to the section `link` names. The full card (question, thread, options with descriptions, free-text answer, "Ask back") is shown in that document, right after the heading the link names, or at the top of the document with a note when the link names no section or the heading is not found; the user answers there, with the document as context. So give every decision a `summary` and a `link` to a published document of the topic (`NN`, `NN-M`, a doc id or `reports/<file>.md`, with ` §<heading>`), and write the background the user needs into that section. A decision without a document link (none, a ruling `#4` or a map node `N4`) keeps its full card folded under its row in the panel. `respond` and `decision add` warn `DECISION_WITHOUT_SUMMARY` and `DECISION_WITHOUT_DOCUMENT_LINK` for such open decisions (warnings, not errors; the decision is written). The decision views (`decision list`, the page) carry `summary` and `linkTarget` (`{docId, topic, label, title, section}`, or null); `read` lists `summary` and `link` under `openDecisions`; `DECISIONS.md` shows the summary.

Also: `decision add <file> --apply` (a file in the same `decisions:` format, entries without `answer`), `decision list [--round N] [--status all] [--project-wide] [--format markdown]`, `decision answer DQ-0003 --option No --quote '<words>' --apply`, `decision withdraw DQ-0003 --reason ... --apply`. `read` reports answers given in the Web UI under `answeredDecisions`.

**Threads under a decision.** On an open decision the user can "Ask back" in the Web UI instead of answering: the question becomes a feedback item whose target is the decision (`target: dq:DQ-0003`; `read` lists it under `items` with `decision: {id, question, status}`), the decision stays open and the page shows it as waiting for the agent. Reply under the decision with `replies: [{to: DQ-0003, body: ...}]` in `respond` (or `to: ANN-…`, the ask-back's id): the reply answers its waiting ask-backs, or, when none waits, is posted under the decision; it is shown in the decision's thread on the page (open and answered lists) and in `DECISIONS.md`. An open decision whose last thread entry is yours shows as "needs you"; one whose last entry is the user's shows as "waiting for agent" and is not counted as the user's work (`openDecisions[].turn` in `read`: `needs-you` | `waiting-for-agent`).

**An answer that is really a question:** `expnote methodology decision reopen DQ-0003 --reason 'the answer asks what weekly costs' [--reply '<your answer>'] [--model <your model>] --apply`. The stored answer is kept in the thread as the user's words (never deleted), the decision is open again and the reply, if given, is posted under it; the event log records actor `agent` and the reason. Refused (`DECISION_RULED`) while a ruling in force was made from the answer: supersede that ruling first (section (k)) or reply under the decision instead. Only an answered decision is reopened (`CONFLICT` otherwise).

## (d2) Glossary

Each project has a glossary: project-level terms (visible from every topic) and each topic's own. Use the agreed terms in documents, replies and briefs; where you need a term that is not there, propose it. **Agreement is the user's**: you only propose. A term is agreed when the user agrees in the Web UI (the topic page's Glossary panel: Agree, Edit and agree with their own wording, Reject; agreed terms can be retired), or when you record it with the user's own words as `basis`, under the same rules as a ruling's basis (rule 5: `relayed[i]`, a user-authored `ANN-…`, an answered `DQ-…`). Never mark a term agreed without the user's words: there is no `status` key, and a basis that is not the user's words is refused (`USER_ONLY`, `USER_WORDS_REQUIRED`, `CONFLICT`).

```yaml
glossary:
  - term: "retry budget"
    definition: "How many retries one request may use before it fails."
    aliases: ["retry limit"]    # words this term replaces; optional
    level: topic                # topic (default) | project
  - term: "cache line"
    definition: "The unit of transfer between cache and memory."
    level: project
    basis: relayed[0]           # the user said so: recorded as agreed
```

One live (not retired) term per name per level, compared case-insensitively: proposing a name already proposed or agreed at that level is refused (`CONFLICT`); the same entry with a `basis` agrees a proposed one (with your wording). A topic-level term may refine a project-level term of the same name: inside that topic the topic's agreed entry is the one in force (`refines` / `refinedBy`, `inForce`). The proposer recorded is the entry's `model`, else the brief's model, else `agent`. `read --json` lists the terms the topic sees under `glossary` (agreed and proposed, project-level and the topic's) and the user's glossary actions you have not acknowledged under `glossaryChanges`; they count in `cursor` and are acknowledged by `ack: upto`. `expnote methodology glossary list [--project-wide] [--all] [--format markdown]` lists them; `GLOSSARY.md` is the export.

## (e) Rulings

Illustrative entry (`ANN-0042`, `#4`, `N4`, `DQ-0003` stand for ids of your own project):

```yaml
rulings:
  - title: "Never overwrite an archived response"
    decided: "The archive never overwrites a stored response."
    reason: "User constraint from round 4."
    basis: relayed[0]          # or a user-authored item ANN-0042 (rule 5) or an answered DQ-0003
    category: constraint       # constraint | definition | direction | rejected-route | process
    level: project             # topic (default) | project: visible from every topic
    supersedes: ["#4"]         # optional; ruling ids (e.g. TOY-DEC-0004) or "#4"
    map: [{node: N4, effect: rejected}]   # optional link to the topic map
  - decision: DQ-0003          # turn an answered decision into a ruling, linked both ways
    title: "Normalisation"
    category: direction
```

Without `basis` a ruling is only `proposed`. Add `adds: "<what your wording adds>"` to an entry only when it says more than the user's words (rule 12). One-off commands: `ruling add --title ... --decided ... --quote '<words>' --category constraint --level project [--adds ...] --apply`; `decision rule DQ-0003 --title ... [--adds ...] --apply`. Read them with `rulings [--project-wide] [--all]` and `consensus`. After the user corrects a relayed ruling, the corrected one carries the user's wording and title; the original stays in the history as `corrected`.

## (f) Closing a round

Only the user closes a round. When the user says so in the terminal, transcribe the words (section (n)): `expnote methodology round close --quote '<the user's words>' [--note '...'] [--topic T] --agent M --apply`, or `--choice '<dialog JSON>'` when the user picked "close" in a dialog you showed. The words are stored as the user's words of the close (`user_words`), the round's `close_words` points at them, `round list` shows them as `closeWords` (and the quote as `closeBasisQuote`; `null` for a choice), and the round's open decisions stay open (`openDecisions`, carried). Without words: `USER_WORDS_REQUIRED`, exit 7 for `round close` under either name (`methodology` or `discuss`); in `respond`, `round: {close: true}` without `quote` or `choice` (and without the old `basis`) is `USER_WORDS_REQUIRED` with exit 5 until the project is adopted and exit 7 after.

A round close writes the export bundle (section (p)) after it commits, when `methodology export-dir --set DIR --apply` has been run: the close's JSON carries `export` (`written`, `exportDir`, `files`, `counts`). Without a directory the close still stands and warns `EXPORT_DIR_UNSET`; a bundle that cannot be written warns `EXPORT_FAILED` and the close still stands; `methodology export --apply` writes it afterwards. Without the user's words nothing is closed and nothing is exported.

In `respond` (block style, no quotes needed; `--agent M` names you):

```yaml
round:
  close: true
  quote: "ok, this part is settled"
  note: "settled the normalisation"
```

or `round: {close: true, choice: {question: ..., shown: [...], selected: ...}}`. Until the project is adopted, the older form `relayed: [{quote: ...}]` with `round: {close: true, basis: relayed[0]}` still closes the round on a relayed item; once it is adopted `basis` is refused (`USAGE_RETIRED_KEY`). Rounds: `round list`, `round open --mode documents --note '...' --apply`.

## Main-Line Map connectivity

Use explicit map edges to connect the topic's main line. With two or more active
main-line nodes, **every** node (including N1) needs an active main-line neighbor
or a declared missing input/output. All edge relations count; parent nesting,
evidence references and `links` do not. Rejected, parked, superseded and
non-main-line neighbors do not count. Status is derived from rulings and edges.

Add and link in one `respond` transaction; `ref` is local to that payload:

```yaml
map:
  - add: {ref: next, kind: claim, statement: "The next claim"}
  - link: [N1, supports, next]
```

When the connection is not yet known, describe the gap explicitly:

```yaml
map:
  - add:
      kind: question
      statement: "What completes the argument?"
      missing_upstream: "Need the assumptions or evidence this uses."
      missing_downstream: "Need the conclusion or next test it enables."
  - set: {id: N2, missing_upstream: null}  # explicitly clear a resolved gap
```

`missing_upstream` and `missing_downstream` accept text or null. Outer whitespace
is stripped; internal newlines are preserved. Null, empty or whitespace-only text
clears the field. An omitted field on `set` stays unchanged. Adding an edge does
**not** clear a gap: clear it explicitly when resolved. `needs_next` remains the
next action, separate from these missing connections.

`MAP_UNLINKED_NODES` flags isolated active nodes without either explanation.
`MAP_DISCONNECTED_COMPONENTS` flags multiple separate components (isolated nodes
with declared gaps are exempt from that component warning). `MAP_PENDING_LINKS`
is a quiet reminder of explicit gaps, even when the node has other connections.
A topic with zero or one active main-line node has no connectivity warnings.
Diagnostics always cover the whole topic, including under `map --since-round`.

`read`, `respond`, `brief`, `round close` and `turn check` expose map diagnostics;
`respond` computes them after all operations so add-and-link does not warn midway.
Map warnings are non-blocking: `turn check` still exits 0 unless its existing
turn findings require exit 1. `check` and `doctor` report connectivity warnings;
pending reminders are not health warnings. Brief text and round records do not
store these live diagnostics. ROADMAP exports include the missing fields and a
summary; Mermaid diagnostic comments contain only codes, counts and node IDs.

## (g) Roadmap

One lane per **subject** (ordered, project-defined); inside a lane each **step** has a date and the steps run left to right, earliest first. A step is a subject-level decision, rejected route, established result or open question, never a round. Step kinds: `claim`, `question`, `ruling`, `route`, `risk`, `definition`, and for coarse steps also `result`. Status: `settled` (a ruling in force), `rejected` (a `rejected-route` ruling, or superseded/withdrawn), `established` (supported by documents, not decided by the user), `in_progress`, `open`. You may set only `open`, `in_progress`, `established`; link a ruling in `links` for the rest. A step with `decision: DQ-…` shows that decision and its state in the diagram.

```yaml
# expnote methodology roadmap apply roadmap.yaml --apply   (or `roadmap:` inside respond)
# After the worked example below, this file runs as written: "#1" is the archive
# constraint, "#2" the wave-schedule ruling, DQ-0002 the open date-precision question.
subjects:
  - add: {ref: wave, title: "Wave schedule"}
  - add: {ref: arch, title: "Archive writes", after: wave}
nodes:                         # coarse steps, e.g. for earlier topic folders
  - add: {ref: r1, subject: wave, kind: result, statement: "Earlier folder: late replies in the first two weeks",
          status: established, date: 2026-11-20, folder: 20261110_earlier}
  - add: {subject: wave, kind: ruling, statement: "Three waves, four weeks apart", date: 2026-12-03,
          links: ["#2"], depends_on: [{node: r1, label: explains}]}
  - add: {subject: wave, kind: question, statement: "Date precision of the export", date: 2026-12-03,
          decision: DQ-0002, needs_next: "a report on timestamp rounding"}
  - add: {subject: arch, kind: definition, statement: "Never overwrite an archived response", date: 2026-12-03,
          links: ["#1"]}
```

`links` take ruling ids or `#N`; a link to a ruling that was later reinstated follows the reinstated copy. `ref` aliases (`def`, `r1`) are valid only inside the file that defines them; later files use the ids the command returned (`L1`, `R1`). Steps of a topic come from its map; give them a lane and a date in `respond`: `map: [{set: {id: N3, subject: L2, date: 2026-12-03, needs_next: "..."}}]` (`add` takes the same keys plus `kind`, `statement`, `evidence: ["19-1 §2"]`, `own_status`). A coarse step depends on a topic step with `depends_on: [{node: "<topic>:N3"}]`. Cross-lane arrows appear only for recorded dependencies (map edges, `depends_on`). Read it with `roadmap` (markdown), `roadmap --format mermaid|json`.

## (h) Importing an existing folder

```sh
expnote methodology import /path/to/20261201_topic --topic 20261201_topic --json   # dry run: plan, rounds, passages, warnings
expnote methodology import /path/to/20261201_topic --topic 20261201_topic --apply
```

Names are kept (`17-1_x.md` included); each top-level numbered file opens a closed round; files in a subfolder join the round of the first top-level file that cites them. All become main documents. Every marker line becomes one `marked` item, read as described in "How `by user:` is read". If the folder contains agent replies, set the signatures first and check the plan's `comments` extents and warnings (see "Agent-reply signatures").

## (i) Main decisions

The user reads methodology as a few main decisions, not as a list of rulings. A **main decision** (`MD-0001`) groups the rulings that settle one matter under one short statement, in a roadmap subject (lane). Rulings are methodology decisions: the project's pages and `expnote decision list` never show them; the discussion pages and `methodology rulings` do.

- **The statement is your summary, not the user's words.** Write it as a plain sentence that the member rulings support; never quote the user in it and never cite it as a basis. Pages label it "agent summary", or "your words" when the user wrote it. A statement the user wrote stays as written: `main edit --statement` and `main apply` refuse a different one (`MAIN_STATEMENT_USER_WORDS`; a batch then writes nothing), while its date, subject and members stay yours to edit.
- **Date**: the day the matter was settled, normally the newest member ruling's date. **Subject**: an existing lane id (`roadmap --format json` → `subjects[].id`); add a lane with `roadmap apply` first if none fits.
- **Members**: rulings in reading order (the one that frames the matter first). A ruling belongs to at most one main decision. Superseded or withdrawn rulings may stay in their group as history; a group whose rulings all ended shows as not in force. Grouping changes nothing in a ruling, its review state or the confirmation queue.
- **The main decision is what the user counts.** `CONSENSUS.md` counts main decisions in force and, separately, ungrouped rulings ("14 decisions · 3 ungrouped"); member rulings are listed under each main decision. The topic page shows them, read only, in its folded "Rulings (old model)" part. Too many rulings for one matter: group them, and retire the ones a later ruling restates with `ruling supersede` (section (k)).
- Group when a round closes, or when the user asks; leave a ruling ungrouped when no group fits.

One-off commands (each a dry run without `--apply`): `main create --subject L2 --date 2026-12-02 --statement "..." -m TOY-DEC-0012 -m TOY-DEC-0013 --author <your model> --apply`, `main assign MD-0003 TOY-DEC-0015 --apply`, `main unassign TOY-DEC-0015 --apply`, `main reorder MD-0003 <all members in order> --apply`, `main edit MD-0003 --date 2026-12-03 --apply`, `main list [--topic T]`, `main show MD-0003`.

For many rulings at once write a batch file, show the dry run to yourself, then apply it (`expnote methodology main apply groups.yaml --author <your model> --apply`). Illustrative file (ids are invented; use yours):

```yaml
main_decisions:
  - subject: L1                      # new: no id
    date: 2026-12-02
    statement: "The goal is a complete archive under a fixed storage budget"
    members: [TOY-DEC-0012, TOY-DEC-0014, "#181"]
  - subject: L3
    date: 2026-12-03
    statement: "Quality checks use a held-out sample only"
    members: ["#190", "#191"]
  - id: MD-0002                      # existing: only the keys given change
    date: 2026-12-01
    members: ["#175", "#176"]        # replaces its member list, in this order
unassign: ["#199"]                   # back to Ungrouped
```

A ruling listed under a different main decision moves there (the dry run lists it under `moved`). Errors: `MAIN_SUBJECT_UNKNOWN` (not a lane), `MAIN_NOT_METHODOLOGY` (an execution decision), `MAIN_MEMBER_TAKEN` (already grouped; unassign it or list it in a batch file).

## (j) The review queue

```sh
expnote methodology review list [--topic T] --json      # target, statement, the user's words, the adds note
expnote methodology review confirm TOY-DEC-0012 dq:DQ-0003 --authorized-by "<the user's words>" --apply
expnote methodology review confirm --file targets.yaml --authorized-by "<the user's words>" --apply
expnote methodology review flag TOY-DEC-0014 --adds "reads 'soon' as within a week" --apply
expnote methodology review delegate --on --authorized-by "<the user's words>" --apply   # or --off
expnote methodology review list --delegated [--topic T] --json   # confirmed for the user under the setting
```

Targets: relayed words `ANN-0007`; a relayed answer `DQ-0003` or `dq:DQ-0003`; a ruling by id (`TOY-DEC-0012`), `#12`, its number, or `decision:research:12`. `review confirm` accepts any item recorded on the user's behalf that is in force and not yet reviewed, flagged or not; it refuses one that is not in force or already confirmed, corrected or rejected (`REVIEW_NOT_PENDING`) and runs only with `--authorized-by` (`USER_ONLY`). The event log records the confirmation with actor `agent-for-user` and the user's words, so it never reads as the user's own click; `rulings` shows `reviewedBy: agent-for-user`. A ruling card that stands for its relayed words or relayed answer settles them too (`alsoSettled`). `--file` takes a YAML list of targets (or `targets: [...]`). `review flag` puts an item in the queue with a note, or replaces the note; it also takes an item confirmed for the user under delegated confirmation back to the queue. Only the user corrects or rejects (Web UI). `review delegate` turns delegated confirmation on or off (rule 13a) on the user's words only; the setting row records who set it (`user-ui` or `agent-for-user`), when, and the words. `review list --delegated` lists what was confirmed for the user under it and can still be reviewed, each with `at`, `authorizedBy` and `setBy`.

**Repairing plan review marks (`review --sync`).** `methodology review` without a subcommand lists what is under review. For each confirmed result analysis of a linked, non-exempt plan, `--sync` checks for marks on active `tests` targets. It marks Decisions in `decided` or `review` and Questions in `open`, `answered` or `converted`. The preview lists missing marks and exits 4 even when the list is empty. `--apply` records missing marks, moves the affected `decided` Decisions to `review`, and exits 0 even when there is nothing to repair. It appends an audit line when it writes marks. `--agent M` names the writer and defaults to `system`. The repair preserves previously cleared marks and records the confirmation reason as system or agent text. `plan close` and `plan advance --to closed` run the same repair before the close gate. Both checks report outstanding repairs as FAIL `LOOP.REVIEW_MARK_MISSING` and exit 1.

## (k) Rewording and retiring your rulings

```sh
expnote methodology ruling reword TOY-DEC-0012 --decided "<closer to the user's words>" --why "drop the added scope" --clear-flag --apply
expnote methodology ruling reword --file reword.yaml --apply
expnote methodology ruling supersede TOY-DEC-0009 --by TOY-DEC-0012 --reason "0012 says it again" --authorized-by "<the user's words>" --apply
```

`reword` changes the title, decided text or reason of a ruling **you** worded that the user has not confirmed, corrected or rejected (`relayed`, `comment` and the `-unreviewed` states); same id and number, its version goes up, the previous wording stays in the decision store's event log (actor `agent`, with `--why`) and the Web UI shows "reworded by agent on <date>" with the previous wording folded. Any other ruling is refused (`RULING_NOT_REWORDABLE`): you never rewrite what the user signed off. The flag is kept unless you pass `--clear-flag` (drops the flag and its note: use it when the reword removes exactly what the note said was added) or `--adds` (sets or replaces the note); not both. `--file` takes a list (or `reword: [...]`) of `{target, title?, decided?, reason?, why, clear_flag?, adds?}`, applied all or nothing. A main decision's statement is never changed by a member reword.

`supersede` retires a ruling in force that a later ruling in force restates, on the user's instruction (`--authorized-by`): OLD becomes superseded by NEW, leaves the rulings in force and the review queue, and moves to History in the consensus record. A ruling has one basis quote, so OLD's stays reachable from NEW (`restatedFrom` in `rulings`, "Restates …" in `CONSENSUS.md`, the predecessor card in the Web UI). When NEW is in no main decision it takes OLD's place in OLD's main decision; OLD stays listed there as history. Refused: OLD or NEW not in force (`RULING_NOT_IN_FORCE`), OLD = NEW (`RULING_SUPERSEDE_SELF`), an execution decision or a different scope (`RULING_DOMAIN_MISMATCH`).

## (l) The end of a turn: briefs, items marked as handled, `turn check`

The user works in the Web UI, tells you "done, your turn", and comes back to the page. When they return, the page must already show what you found this turn and what they now have to do.

```sh
expnote methodology brief --body-file brief.md --model <your model> [--topic T] --apply   # or brief: in respond
expnote methodology turn check [--topic T] [--json]                                       # read-only; exit 0 clean, 1 with findings
```

**Brief.** Short markdown (at most 2000 characters): what you found, what changed, what the user should look at. Stored with the round, author model recorded, never edited; many per round, the newest is the latest. When it is stored it records the documents published in the topic since the previous brief and the decisions open at that moment (each marked `needs-you` or `waiting-for-agent`) and the items in the user's review queue. The topic page shows it first, above everything else, as "Latest from the agent (date) · the brief · New documents · Needs you", older briefs folded; the project home shows one line per topic with the date of the latest brief and the "needs you" count; `FEEDBACK.md` lists the briefs under the topic's section; `read` reports the latest under `latestBrief`.

**"Needs you" counts the user's work only:** open decisions whose turn is the user's, items to confirm (the review queue) and your open questions to the user. Decisions waiting for your reply to an ask-back and feedback items waiting for you are shown as yours ("waiting for the agent"), never in a "needs you", "undecided" or "to confirm" number.

**Items marked as handled.** A feedback item of the user's marked as handled waits for nobody: `read` does not deliver it, it is in no awaiting count and not in the turn check; reopened, it is delivered again. Only the user marks or reopens; for many items you answer elsewhere, reply once with `replies: [{to: round:2-5, body: ...}]`.

**`turn check`** (also reported as warnings by `read` and in the result of `respond`); each finding carries `items` and a `remediation`:

| Code | When |
|---|---|
| `UNPUBLISHED_DOCUMENTS` | files in the topic folder named like documents (`NN_slug.md`, `NN-M_slug.md`, `reports/…`) that are not tracked: publish them, or move scratch files out of the folder |
| `ANSWER_NEEDS_FOLLOW_UP` | decisions the user answered (in the Web UI) since your last `respond` with neither a ruling made from the answer nor your reply under the decision; an answer written as a question should be reopened or replied to |
| `USER_ITEMS_UNREPLIED` | the user's items of the open round that wait for you and have no reply from you |
| `NO_BRIEF_SINCE_USER_ACTIVITY` | the user did something in the topic (answer, comment, ask-back, confirm, correct, mark as handled) or a document was published after the latest brief |

## (m) Methodology records: Rulings, Decisions, Questions, Findings, Risks

The methodology store keeps a project's methodology as linked records: **Rulings** (`RUL-0001`, the few project-wide principles, in four sets: `subject`, `constraints`, `main-line`, `evaluation`), **Decisions** (`DSN-0001`, one design point each: question, options, chosen option, the user's answer text (`answerText` / `words[].quote`), and the agent's note (`reasons`)), **Questions** (`QST-0001`, open until Findings answer them), **Findings** (`FND-0001`, one statement, a grade and at least one source), **Risks** (`RSK-0001`, with a fallback) and **working agreements** (`WA-0001`). Records are joined by typed links (`supports`, `contradicts`, `tests`, `produced`, `supersedes`, `depends-on`, `raised-in`); a link the rules do not allow is refused (`LINK_RULE_VIOLATED`, exit 2). These records live beside the topic records of sections (d)–(k); until the project is adopted into the new model (section (o)) the old `decision …` (`DQ-`) and `ruling add|supersede|reword` commands still act on the old records, and after it they are retired (`RETIRED_COMMAND`, exit 2) and the old rows are read-only archive.

**Reads** (no `--apply`; add `--json`):

```sh
expnote methodology status                       # counts: Rulings, Decisions (agentDefault: decided by an agent), open Questions, Risks, batches; `requestedPlans`: user-requested plans no record links yet
expnote methodology queue                        # waiting Blueprint proposals and Ruling texts, open Decisions and Decisions under review ({count, blueprintProposals, rulingTexts, openDecisions, reviewDecisions, items}); also in `expnote next --owner user` as methodology-* kinds
expnote methodology ruling list [--all]          # Rulings by set, each with its text in force and its pending text
expnote methodology decisions [--status S|all] [--decided-by user|agent-default] [--doc DOC-… [--section TEXT]] [--fields id,status,…]
                                                   # rich cards: chosen, answerText (the user's typed text), reasons (the agent's note, "" for Web-UI answers), willSupersede, words, sources, findings, plans, raisedIn, dependsOn, supersedes, topic; --doc/--section filter by citing document/section (rows gain doc, section, ref, anchor, citedVersion, found, index)
expnote methodology questions [--status open|answered|converted|dropped|all] [--doc DOC-… [--section TEXT]] [--fields …]
                                                   # question cards with findings and sources; --doc/--section as on decisions
expnote methodology risks [--status open|realized|retired|all] [--fields …]  # risk items with raisedIn and sources
expnote methodology agreements [--all] [--fields …]           # proposed ones: inForce false (your proposal, not yet the user's); rows carry the user's words
expnote methodology glossary list --project-wide # terms: status, proposedBy, inForce
expnote methodology review                       # Decisions and Questions under review, one item per open review mark
expnote methodology show <id> [--record]         # any record or object: fields, links, sources, history, the user's words; a Decision's record adds chosen, answerText and answers[].quote / answers[].words.quote (the user's typed text) beside reasons (the agent's note); a document's record view adds `records` (the section-anchored Decisions/Questions citing it) and `raised`; a topic/document/annotation adds `raised` (records raised in its topic); an annotation adds `replies` (its thread)
expnote methodology topic show [<topic>]         # documents, rounds, open decisions and `raised`: the records raised in the topic
expnote revision <sha> [--json]                  # a published revision's {sha, title, text, files} by hash; text mode prints 1-based line numbers
expnote note show <stem> [--include-body]        # a note's outline, backlinks, history, sourceChanged and pendingPublication (plus body with --include-body)
expnote template list                             # the template catalog (kinds, sources, files)
expnote template show <kind>                      # one template (plan, exec, ev, appendix, res, analysis, methodology) with its text
expnote methodology source list <id>             # a record's source references
expnote methodology trace DSN-0001 [--depth 1-3] # a Decision's chosen, answerText (user's text) and reasons (agent's note), words, sources, Findings (with sources), plans, dependents
expnote methodology map [--format json|mermaid] [--with-sources] [--all]  # {nodes, edges, orphans} generated from the live links
expnote methodology check [--apply]              # structure and source checks; exit 1 on a FAIL
```

`map` is generated on every read and stores nothing: a node is a Ruling (proposed or in force), a Decision (open, decided, review), an open Question, an open or realized Risk, a recorded Finding, or a Plan that is not exempt (section (m)) and that a live link touches; an edge is a live link between two nodes (`raised-in` is not drawn); `orphans` are the nodes without an edge. Superseded, withdrawn, retired and retracted records are left out unless `--all`; `--with-sources` adds each node's source references as leaves. The same command with `--topic` or `--since-round` reads a topic's map instead (Main-Line Map connectivity; `"archived": true` once the project is adopted), and so does `map` without options on a project that is not adopted, has a topic and holds no record of the new model (Ruling, Decision, Question, Finding, Risk); `--with-sources` or `--all` together with `--topic` or `--since-round` is `USAGE_BAD_OPTION`, exit 2.

Whether a record is in force or superseded is its own status (`state` of a Ruling, `status` of the others); `show` lists `supersededBy` only for a record whose status says it was replaced. `show <id>` takes a record id, a brief, batch, term or agreement id, or an alias; a document id (`DOC-…`) shows the document version with line numbers, and with `--record` the document's record view (fields, links, sources, history) instead. On an adopted project it also takes the old ids the archive holds: `PRJ-DEC-0103` (the project's ruling prefix), `DQ-0025`, `MD-0001`, `map:<topic>:N4`, `roadmap:R1`, and the short forms `N4` (one hit; two topics holding the node are `AMBIGUOUS`, exit 3, with the candidates), `R1`, `#103`, `D-103`, `DEC-103` and `decision:research:103`. Such a record shows the old row read-only under `archive` (`table`, `key`, `row`, `readOnly`), and `successors` names what replaced it: the records whose `supersedes` link points at it, the working agreements whose `replaces_json` names it, and the glossary terms with it as `basis_id` (`none: true` when nothing did). A row someone deleted by hand is `ADDRESS_NOT_FOUND` (exit 3), and `check` does not treat it as an error; `methodology adopt` lists those gaps. `decisions` lists open, decided and review ones unless `--status` says otherwise; `questions` and `risks` list open ones. `rulings` (without `list`) is the old topic rulings view of section (e).

**Reading a user's Decision answer.** When a user answers a DSN in the Web UI, their chosen option is `chosen` and any typed text is in `answerText` (as well as `answers[].quote` / `words[].quote` on `show`, and `words[].quote` on `decisions`/`trace`). `reasons` is the **agent's** note and is always empty (`""`) for Web-UI answers — an empty `reasons` NEVER means the user typed nothing.

**Citing a document section.** `decision new` and `question new` (and the `decisions`/`questions` entries of a `respond` file, as `doc`, `section` and `doc_version`) take `--doc DOC-…` to cite a document as a source, `--section §<heading>` to anchor the record at that section (an anchor the cited version does not hold is refused), and `--doc-version N` for a non-current version. The Web UI then shows the record at that section of the document, and `show <DOC> --record` lists it under `records` with its `ref`, `anchor`, `citedVersion`, `index` and `found`; `decisions`/`questions --doc … --section …` query the same placement directly. An open or under-review Decision, or an open Question, that cites a document without a section is flagged by `check` as `METHOD.DECISION_DOC_NO_SECTION` (a WARN).

On an open DSN card, **None of the above** asks the user for a sentence about what the options are missing. The DSN stays open. `methodology decisions --status open --json` gives the latest sentence as `optionFeedback` on that Decision, and `methodology show DSN --json` gives the `request-options` history events and their verbatim user words. Use that feedback to add suitable choices with `decision option-add`.

**Writes** are yours, the agent's. Each names you: `--agent <model>` (stored as `agent:<model>`), or `EXPNOTE_ACTOR=agent:<model>` in the environment; without it the write is refused (`USAGE_BAD_ACTOR`, exit 2). Without `--apply` a write runs on a copy of the store and prints the same `data` with `"applied": false` (exit 4); nothing is written. With `--apply` it writes `"applied": true`, appends the audit line and refreshes the `_expnote/` exports.

```sh
expnote methodology ruling propose --set main-line --title T --text-file F --topic <topic, DOC or plan id> [--reason R] [--supersedes RUL-…] --agent M --apply
expnote methodology ruling amend RUL --text-file F --reason R [--topic T] / ruling retire RUL --reason R / ruling withdraw RUL
expnote methodology decision new --title T --question Q --option a='…' --option b='…' [--describe a='…'] [--recommend a] [--allow-single] [--topic T] [--raised-in ID] [--depends-on ID] [--supersedes ID] [--doc DOC-… [--section §…] [--doc-version N]]
expnote methodology decision default DSN --option a --method-ref '<citation>' --reasons R
expnote methodology decision flag DSN --reason R [--source FND]
expnote methodology decision keep DSN [--reasons R] / decision change DSN --option b --reasons R    # agent-default ones only; change always takes --reasons
expnote methodology decision option-add DSN --option c='…' [--describe D] [--recommend]
expnote methodology decision withdraw DSN --reason R
expnote methodology question new --text Q [--raised-in ID] [--doc DOC-… [--section §…] [--doc-version N]] / question answer QST --answer A --finding FND / question convert QST --to DSN
expnote methodology plan link PLAN --tests DSN-or-QST [--tests ID] --prediction P
expnote methodology plan request PLAN (--quote Q | --choice J) [--tests ID] [--prediction P]
expnote methodology finding add [--plan PLAN] --statement S --grade real-training|toy|derivation|literature --source '<json>' [--supports ID] [--contradicts ID]
expnote methodology finding no-consequence FND --reason R | --clear / finding retract FND --reason R [--superseded-by FND]
expnote methodology review --sync [--agent M] [--apply]                 # repair missing plan review marks
expnote methodology source add ID --kind K --target T [...] | --file ROOT:REL | --uri URI --title T / source check REF / source refresh REF / source remove REF --reason R
expnote project mount list                      # the registered external roots (add/remove are the user's)
expnote methodology risk add --statement S --fallback F [--depends-on DSN] / risk set RSK --status realized --evidence FND --note N | retired --note N | open
expnote methodology link add SRC REL DST [--note N] / link remove SRC REL DST --reason R
expnote methodology agreement propose --text T [--note N]
expnote methodology load FILE.yaml [--agent M] [--apply]      # a batch; after adoption only (section (o))
expnote methodology export-dir [--set DIR | --clear] [--apply] [--json]   # section (p)
expnote methodology export [--dest DIR] [--exported-at T] [--apply]       # the bundle
expnote methodology restore-export DIR [--apply]                          # verify, then restore
```

Options marked `ID` repeat (`--supersedes A --supersedes B`). `decision flag` on a Decision the user decided needs `--source FND-…`, a recorded Finding (`REVIEW_NEEDS_FINDING`, exit 2, without it); a retracted Finding is linked to nothing new (`FINDING_RETRACTED`, exit 5). An agent name is `agent:` and ASCII letters, digits, `.`, `_` and `-`, with at least one letter or digit (`--agent claude-opus-5.5`). `user`, `web` and `system` are not agent names: `--agent user`, `agent:web` or `EXPNOTE_ACTOR=agent:system` is refused (`USAGE_BAD_ACTOR`), by the store as well, for whoever acts or relays; so is a look-alike (full-width letters, a zero-width character, or `.`, `_` and `-` around the name: `agent:user.`, `agent:_web`). A file option reads only a regular UTF-8 file: `--text-file`, `--choice-file`, `doc new|publish|import-comments --from`, the `respond` file, `ruling reword --file`, `review confirm --file`, `roadmap apply`, `main apply`, `decision add`, `import --map` and `diagram set --file`. A directory, FIFO or device is refused unread (`USAGE_NOT_A_FILE`), other bytes (Latin-1, UTF-16) are `USAGE_NOT_UTF8`, both exit 2. A `respond` file that gives one key twice in a mapping, or one spelling as two types (`1:` and `"1":`), is refused as a whole (`USAGE_DUPLICATE_KEY`, exit 2, naming the key and its line). Input with a lone surrogate (bytes that are not UTF-8 on the command line, a `\ud800` escape in JSON or YAML) is `USAGE_NOT_UTF8`, exit 2, and nothing is written. The old `ruling reword`, `review flag` and `review confirm` act on old rulings and decisions only; given a `RUL-…` or `DSN-…` they refuse (`USAGE_BAD_ID`) and name the methodology command. Options of `review` go after its subcommand (`review list --json`); before it they are refused. `question answer --finding FND` links the Finding with `supports` unless it already supports or contradicts the Question. `question convert` needs an open Decision (`CONFLICT`, exit 5, otherwise). `finding no-consequence` applies to a Finding a plan produced.

**Before plan approval.** Record the Decision or Question the plan tests and your prediction with `plan link`. If the user asked for the plan, use `plan request` and relay their verbatim request or the terminal dialog they answered. The selected option's `act` is `request` and the dialog shows the plan ID. Tests and prediction are optional for a user request; they are recorded under your name (a `plan-prediction` event and your `tests` link events), and the user's `plan-link` event holds only the request. In a split project a draft plan with no `workflow` row is not exempt: it meets this gate at its first approval. Both commands preview by default and write with `--apply`. Both `expnote plan submit` and `expnote plan advance --to approved` require this record (`LOOP.PLAN_UNLINKED`, exit 5). Plans exempted at schema migration keep their existing workflow and refuse either new recording command (`PLAN_EXEMPT`). The migration warns with `LOOP.EXEMPTION_EMPTY` if the decision store has no workflow IDs to exempt. A previously approved plan can be backfilled once if it has no link record. Use `expnote plan bundle PLAN --sections methodology` for the origin, prediction, tested records and produced Findings.

**Changing an approved plan.** `expnote plan revise PLAN --from-file body.md --expected-sha256 S --reason R --agent M --apply` proposes a new version of the text (body without frontmatter; `S` from `doc show PLAN --json`) and creates a proposed decision. The approved text stays in force and on the page until the user approves that decision: Approve on the plan or decision page, or `decision set DEC --status confirmed --expected-revision DIGEST --authorization "<the user's words>" --apply` with what the user said about this change (citing ids is refused with `FLOW.REVISION_AUTHORIZATION`; after a one-word answer quote your question too). `DIGEST` is the submission digest of what the user read (text, kind, reason, claim, deliverables and impact list with its reasons): `plan revise` prints it (`submission`) and the whole command (`approveCommand`), `plan versions PLAN` lists it under `pending`. Missing, it is `REVISION_NOT_NAMED` (exit 2); replaced since, it is `CONFLICT` (exit 5): show the user the new submission and ask again. A change that expnote does not flag needs nothing more; that is no judgement of the wording. It flags anything in a table, code, a paragraph that names a rule or question id, or a section with rules or a table (not one headed "Questions"); elsewhere, a change that holds or touches a number, a comparison or formula, a deciding word, a comment or strike-through, and a changed name (`task-medium-v2`, an acronym, inline code). Evidence whose labels were filled after it was registered can only be `review`: commit its labels again after the approval. A flagged change in a plan with frozen stages, evidence or a result is refused with `REVISION_IMPACT_REQUIRED` until you give one of two things: `--unaffected "<why>"`, when it changes nothing downstream (a slip in a number that was never used), or `--impact FILE`, which names what happens to every stage (`reuse`/`redo`/`history`), running stage (`finish`/`stop`), evidence page (`reuse`/`review`/`history`) and the result (`reuse-body`/`rewrite`); start from `error.details.suggestedImpact` and fill in the reason under `unaffected` for each reused page that cites the changed rule (it is refused while a reason is empty). An evidence page may be named by its record id or its `EV-…` id. The user sees your reason or list next to the diff; give it in your own words (a sentence that expnote wrote is refused with `REVISION_CLAIM_AUTOMATIC`), and state it again for a text that replaces the first. `--replace --decision DEC` updates the pending proposal; `check` reports `FLOW.REVISION_PENDING` or `FLOW.REVISION_STALE`, and `FLOW.PLAN_PAGE_DRIFT` when a plan page does not hold its approved text: `plan revise PLAN` without `--from-file` puts it back, with no new approval. Frontmatter, new images and closed plans are not revised this way. `expnote plan versions PLAN [--diff 1 2]` lists and compares the approved versions.

**Findings from plans.** With `finding add --plan PLAN`, give at least one `plan-material` source for that plan's result analysis. Use `planPart: result` with its result note ID, or `planPart: analysis` with its linked workspace analysis ID. The command records the Finding and its `produced` link together. `link add PLAN produced FND` and `produced` links in `respond` and `load` apply the same source rule and refuse exempt plans with `PLAN_EXEMPT`.

**After the result analysis.** When a result analysis is finalised (`res review RES --verdict pass`), expnote marks eligible `tests` targets in a second transaction. A `decided` Decision moves to `review`. Decisions already in `review` and eligible Questions receive a mark for the newly confirmed result. Each mark names the plan and result. `review_marks` is deduplicated on record, source and reason, so a repeat writes nothing, and a mark the user has already reviewed is not added again. Neither the mark nor its reason is ever stored as the user's words. If the process stops between the result commit and this step, `methodology check` and `expnote check` report FAIL `LOOP.REVIEW_MARK_MISSING` and exit 1. Run `methodology review --sync` (preview, exit 4) and then `--apply` (exit 0; `--agent M` or `system` names the writer). `plan close` and `plan advance --to closed` write the same missing marks before they check the close gate. A plan exempted at schema migration triggers none of this (section (m), `LOOP.EXEMPTION_EMPTY`).

**Closing a plan.** `plan close` and `plan advance --to closed` check the methodology close gate. A plan with an active `tests` link needs at least one recorded Finding from its result analysis (FAIL `LOOP.NO_FINDING`), even if the target Decision was withdrawn. Each recorded Finding with an active `produced` link must still cite the plan result or a linked analysis (`FINDING_NEEDS_PLAN_SOURCE`) and must be linked to methodology — a live `supports`/`contradicts` to a Decision, Ruling, Question or Risk, or a Decision, Question or Risk whose `raised-in` points at it — or marked with `finding no-consequence` (FAIL `LOOP.FINDING_UNRESOLVED`, which names the Findings). A `plan request` without tests can close without a Finding and gets the WARN reminder `LOOP.USER_PLAN_REMINDER`. A plan that is neither exempt nor has a link record is refused (FAIL `LOOP.PLAN_UNLINKED`); where the store has not been moved to schema 14 yet, the plans in the decision store's `workflow` are the exempt ones, the same set the move freezes. A refused close has already written the review marks of section 8.3 and may have moved a Decision to `review`: the error says so (`details.reviewMarksWritten`); `plan withdraw` is not gated, and `--force` skips the lifecycle gates, not this one. When the result analysis found nothing worth recording, add one Finding and mark it "no consequence for the method" with its reason.

**Sources.** A Finding cites at least one source; a Decision, Question or Risk may cite sources too. `--source` (on `finding add`) is a JSON object with the keys of `source add`: `kind`, `target`, `planPart`, `version`, `anchor`, `title`, `citation`, `library`, `vaultRoot`, `note`, `location`, `provider`. The kinds: `plan-material` (`planPart` `plan`, `evidence` or `result` with the note id, or `analysis` with `<workspace>:<doc id>`), `document` (a `DOC-…` id and its `version`), `markdown` (an absolute path to a `.md` file), `zotero` (the 8-character item key; you give `title` and `citation`, taken from your Zotero tool; `library` is `group:<id>` for a group library), `obsidian` (a path relative to the vault, the project's unless `vaultRoot` names another), `file` (`<root-id>:<relpath>`, a file under an external root the user registered; `--file` on `source add` and `finding add`; its sha256 is snapshotted when you cite it; `title` defaults to the file name) and `uri` (an `https`, `http`, `notion`, `obsidian` or `zotero` link; `title` is required; it is never fetched, so it stays `unchecked`; `--uri`). `file` and `uri` also take `location` (a line or section) and, for a uri, `provider`. See which roots exist with `expnote project mount list`; **registering or removing one (`project mount add|remove --apply`) is the user's act (an interactive terminal and the root id typed back; from an agent it is `USER_ONLY`, exit 5): never run it and never work around that check**: ask the user to register the root. A `file` source whose root is removed or whose path now crosses a link reads as `missing`; an unknown root is `EXTERNAL_ROOT_UNKNOWN`, a path that leaves the root `FILE_REF_INVALID` or `FILE_REF_OUTSIDE_ROOT`, a disallowed link `URI_REFUSED`. Legacy `markdown` sources outside every registered root carry `unrooted: true` in JSON (advisory; they still work). `anchor` is `§<heading number or title>` or `"<words>"`. expnote reads a target to store its title and sha256 and never writes it; it never contacts Zotero. Each source in JSON output carries `state` (as last checked: `ok`, `changed`, `missing`, `unchecked` for Zotero), `url` (what the page opens) and `path` for files.

**`check`** reports `{level, code, where, message}`: FAIL `METHOD.FINDING_NO_SOURCE`, `DOC.TEXT_MISSING`, `METHOD.PLAN_DANGLING` (a plan record has no matching indexed plan), `LOOP.PLAN_UNTESTED` (a methodology plan has no live tests link), `LOOP.REVIEW_MARK_MISSING` (a finalised result analysis whose tested records carry no review mark, repaired by `review --sync`); WARN `METHOD.DECISION_NO_FINDING` (a Decision the user decided has no supporting Finding), `METHOD.QUESTION_STALE` (30 days without a link change), `METHOD.RISK_NO_LINK`, `METHOD.ORPHAN` (a map node with no other node's edge), `METHOD.RULING_SOFT_LIMIT` (more than 15 in force), `LOOP.REVIEW_OPEN` (under review for 14 days), `LOOP.USER_PLAN_REMINDER` (a user-requested plan without tests closed without Findings), `LOOP.PLAN_UNLINKED` (an approved plan that is not exempt has no link), `LOOP.EXEMPTION_EMPTY`, `SOURCE.CHANGED`, `SOURCE.MISSING` (also a document anchor not found; an Obsidian note may be named where the same content now lies), `SOURCE.UNREADABLE` (the target cannot be read or is not a regular file; the other sources are still checked); INFO `SOURCE.NEWER_VERSION`. Warnings alone, including the warnings in section 8.4, exit 0. Both checks report `LOOP.REVIEW_MARK_MISSING` as FAIL and exit 1. `methodology check` reads targets. `check --apply --agent M` also stores each source's state (`missing` for a target that is no longer a regular file, `unchecked` for one it cannot read). When a target changed and the citation still holds, `source refresh REF`; when it no longer holds, `source remove` (and retract the Finding if needed).

**What only the user does.** Approving or rejecting a Ruling text, answering a Decision, reopening one the user decided, agreeing to an agreement or a term, adding the user's own agreement or term, retiring an agreed one, dropping a Question and closing a round are the user's acts. You run them for the user only with the user's words, transcribed as section (n) says; without them the act is refused (`USER_WORDS_REQUIRED`, exit 7, under either name, `round close` included), and so is a `supersedes` link from a Decision that is already decided. A `supersedes` link you add to an open Decision takes effect when that Decision is decided (by the user's answer, when it supersedes a Decision the user decided); while it is open, reopened or withdrawn, it keeps nothing superseded, and a Decision an agent decided keeps no Decision the user decided superseded unless the link was added on the user's words. When the user answers, keeps or changes a Decision whose link you added points to a Decision the user decided that is not superseded by this very Decision (its latest supersession), the user's words name that Decision (`DSN-…` in the dialog of a choice, or in the quote); otherwise it is refused (`SUPERSEDE_NOT_SHOWN`, exit 7) and nothing is written: ask again with a dialog that shows both the answered Decision's own id and that id, or, when the message offers it, remove your link (`link remove`, it has not taken effect) and submit the same answer. An act on the user's words settles at once: nothing waits in a queue for a later confirmation. Your proposals (Rulings, agreements, terms) are listed as proposals and stay out of force until the user approves them.

```sh
expnote methodology decision answer DSN --option a (--quote Q | --choice J | --choice-file F) [--reasons R] --agent M --apply
expnote methodology decision reopen DSN (--quote|--choice|--choice-file) [--reason R]   # without words: only one an agent decided
expnote methodology ruling approve RUL --text-id N (--quote|--choice|--choice-file) / ruling reject RUL --text-id N (...)
expnote methodology agreement approve WA --expected-text T (...) / agreement retire WA [(...)] [--reason R] / agreement add --text T (...) [--note N]
expnote methodology glossary agree TERM --expected-version N (...) / glossary retire TERM [(...)] [--reason R]
expnote methodology question drop QST --reason R (...)
expnote methodology round close [--topic T] [--note N] (...)
```

An approval names what the user saw: the pending text's `textId` (`ruling list`), the agreement's text, the term's `version` (`glossary list`); a text that changed since is a `CONFLICT` (exit 5), and you show the user the current one. `agreement retire` and `glossary retire` without words withdraw your own proposal. `glossary agree` takes a project-level term; a topic's term is refused (`USAGE_BAD_OPTION`): the user agrees it on the topic page, or you record it with the user's words as `basis` (section (d2)). `decision answer` and `decision reopen` with a `DQ-…` id act on the old decisions of section (d) as before. `data.words` lists the words stored.

## (m2) Methodology Blueprint

The **Methodology Blueprint** is the whole-picture view of a project's method:
an ordered, user-approved pipeline of steps arranged in a small grid of **phases**
(columns) and **parts** (rows), where each step points at the Rulings, Decisions,
Questions and Risks behind it. A Blueprint never mutates those records: a step's
**state** (`settled`, `settled_unconfirmed`, `only_in_document`, `open`,
`under_review`, `in_conflict`, `missing` or `postponed`) is always computed live
from the linked records, the step's disagreement note, its document pin, its
`not_needed_because` reason, or their absence. Approved versions are immutable
snapshots; editing or re-proposing creates a new immutable version, and a
proposal (at most one waiting at a time) needs the user's approval to become the
current version.

Everything is under `expnote methodology blueprint`:

```sh
expnote methodology blueprint show [--version N] [--format markdown|json] [--json]
expnote methodology blueprint export-template [--proposal] [--out FILE] [--json]
expnote methodology blueprint propose FILE [--reason TEXT] --agent MODEL [--apply] [--json]
expnote methodology blueprint diff [--from V] [--to V] [--json]
expnote methodology blueprint approve --revision N --agent MODEL (--quote Q | --choice J | --choice-file F) [--apply] [--json]
expnote methodology blueprint reject --revision N --agent MODEL (--quote Q | --choice J | --choice-file F) [--apply] [--json]
```

- **`show`** renders the current approved version (or the waiting proposal when
  nothing is approved yet, or `--version N` for one historical approved
  version with the exact text it had then): the generated "Version to build
  first" line, the grid, the pipeline outline, needs-attention steps, and all
  live records sorted. `--format markdown` is the compact text form, following
  the Web UI's flow view (each part once per phase, steps carried over from an
  earlier phase marked `→`); `--json` returns the full deterministic payload
  (`generatedLine`, `grid`, `flow`, `attention`, `steps`, `allRecords`,
  `versions`, `defaultDiff`, `proposal`, `current`). Each step carries its
  `shortLabel`; `flow.phases[].carriedOver` lists, per phase, the steps carried
  over from an earlier phase with their real `state`.
- **`export-template`** writes valid YAML for the current approved version (the
  waiting proposal with `--proposal`, or an empty starter template when none
  exists) to stdout or `--out FILE`, ready to edit and pass unchanged to
  `propose`. Any withdrawn or otherwise terminal records referenced by that
  version are left out and reported (`omittedRecords` in `--json` and a
  `BLUEPRINT_TEMPLATE_OMITTED_RECORDS` warning on stderr, plus a summary line
  with `--out`).
- **`propose FILE`** validates the whole file (unknown or terminal record ids,
  duplicate step keys, `later` without a valid `now` `extends`, a record both on
  a step and in `record_groups`, bad `also_phases`, bad document versions) and
  prints a short step-by-step semantic diff (`added`, `removed`, `moved`,
  `reworded`, `state_changed`, `records_changed`); pass `--json` when you want
  JSON output. Without `--apply` it exits `4` and writes nothing. With `--apply`
  it stores a waiting proposal, moving any prior waiting proposal to `replaced`
  in history.
- **`diff`** compares two approved versions (`V` is an approved version number,
  `current` or `proposal`; default is the previous approved version -> current
  approved version).
- **`approve --revision N` / `reject --revision N`** are the user's acts: they
  require `--revision N` matching the exact waiting proposal id
  (`proposal.seq` from `blueprint show` or `blueprint propose`; if
  another proposal has replaced it, the act is refused with
  `BLUEPRINT_NOT_PROPOSED`), plus the user's own words (section (n): `--quote`,
  `--choice` or `--choice-file`; none is `USER_WORDS_REQUIRED`, exit `7`). With
  `--choice`, the selected option's `act` MUST be `approve_blueprint` or
  `reject_blueprint` (never `approve`/`reject`), and the dialog must name that
  exact revision number (`CHOICE_MISMATCH` / `CHOICE_TEXT_MISMATCH`, exit `7`).
  Include the literal phrase `Blueprint revision 3` for revision 3 in the
  question or the selected option. A document version, an unselected
  option or a bare number cannot identify the proposal.
  Approval assigns the next sequential approved version, marks the version
  immutable, and never edits any Ruling, Decision, Question or Risk. Rejection
  keeps the version in history.

The `decision new`, `question new` and `risk add` commands accept an optional
`--step STEP_KEY` when the new record backs a step of the current approved
Blueprint. That stores a non-mutating hint (`blueprint_step_hints`) instead of
changing the approved version: the record still shows as `not_placed` in All
records and appears on that step as `newRecords` ("new, not yet in the approved
version") until a later approved proposal places it on the step.

A complete synthetic proposal file (replace the ids with the live records of
your project; every key of the schema appears here):

```yaml
reason: "Initial method blueprint after round 2"

phases:
  - key: prepare
    title: Preparation
  - key: train
    title: Training
  - key: evaluate
    title: Evaluation

parts:
  - key: data
    title: Data
  - key: model
    title: Model
  - key: loss
    title: Loss
  - key: measure
    title: Measurement

steps:
  - key: dedup-data
    phase: prepare
    part: data
    title: Remove duplicate records
    short_label: Remove duplicates   # optional, one line, at most 40 characters; the name shown in the Web UI overview
    summary: Drop exact duplicate records once at loading, before any split.
    formula: ""
    scope: now            # now | later
    extends: null         # later steps must name the now step_key they extend
    also_phases: []       # optional extra phase keys the step also applies to
    records:
      - id: DSN-0001
        role: settles     # settles | constrains | open | risk
        note: "Deduplicate before the split."
      - id: RSK-0001
        role: risk
        note: ""
    document: null        # optional: {doc_id: DOC-0001, version: 1, section: "§2"}
    disagreement: ""      # one sentence when sources conflict (state in_conflict)
    not_needed_because: "" # non-empty means state settled without a record
    text_still_right: false
  - key: encoder
    phase: train
    part: model
    title: One encoder, fixed width
    summary: Train one encoder of the chosen width; no per-phase models.
    formula: ""
    scope: now
    extends: null
    also_phases: [evaluate]
    records:
      - id: RUL-0001
        role: settles
        note: ""
      - id: DSN-0002
        role: constrains
        note: ""
    document: null
    disagreement: ""
    not_needed_because: ""
    text_still_right: true  # set true when the text is still right after a linked record changed
  - key: warmup-loss
    phase: train
    part: loss
    title: Warm-up loss
    summary: Cross-entropy on every batch during warm-up.
    formula: ""
    scope: now
    extends: null
    also_phases: []
    records:
      - id: QST-0001
        role: open
        note: ""
    document: null
    disagreement: ""
    not_needed_because: ""
    text_still_right: false
  - key: standard-filter
    phase: prepare
    part: data
    title: Standard filtering
    summary: Use the lab's standard filter unchanged.
    formula: ""
    scope: now
    extends: null
    also_phases: []
    records: []
    document: null
    disagreement: ""
    not_needed_because: "Standard practice; no decision to record."
    text_still_right: false
  - key: conflict-check
    phase: evaluate
    part: measure
    title: Reconcile the two validation sources
    summary: The two validation sources disagree on the held-out split.
    formula: ""
    scope: now
    extends: null
    also_phases: []
    records: []
    document: null
    disagreement: "Source A keeps the old split; source B uses the new split."
    not_needed_because: ""
    text_still_right: false
  - key: doc-only-calibration
    phase: evaluate
    part: measure
    title: Calibrate probabilities
    summary: Fit the calibrator described in the evaluation note.
    formula: ""
    scope: now
    extends: null
    also_phases: []
    records: []
    document:
      doc_id: DOC-0001
      version: 1
      section: "§2"
    disagreement: ""
    not_needed_because: ""
    text_still_right: false
  - key: missing-step
    phase: evaluate
    part: model
    title: Pick the tie-break rule
    summary: Tie-breaking between equal scores is not settled yet.
    formula: ""
    scope: now
    extends: null
    also_phases: []
    records: []
    document: null
    disagreement: ""
    not_needed_because: ""
    text_still_right: false
  - key: threshold-schedule
    phase: train
    part: loss
    title: Loss threshold schedule
    summary: Lower the loss threshold over the later training stages.
    formula: ""
    scope: later
    extends: warmup-loss
    also_phases: []
    records:
      - id: DSN-0003
        role: settles
        note: ""
    document: null
    disagreement: ""
    not_needed_because: ""
    text_still_right: false

record_groups:
  - id: DSN-0004
    group: principle      # parked | principle | overtaken
    short_title: "What counts as a duplicate"
    reason: "Applies to every phase."
  - id: DSN-0005
    group: parked
    short_title: "Optional second encoder"
    reason: "Revisit after the first evaluation."
  - id: DSN-0006
    group: overtaken
    short_title: "Old fixed split"
    reason: "Replaced by the split decision."

record_titles:
  - id: DSN-0001
    short_title: "Duplicates removed at loading"
  - id: RUL-0001
    short_title: "One encoder per run"
```

**Short labels.** Give every step a `short_label` (one line, at most 40
characters, inline `$…$` math allowed): the Web UI overview shows each step by
that name, and by its title cut to fit when there is none. Write it as a name,
not a sentence ("Remove duplicates", not "We remove duplicates at loading").
Changing only a label never makes a step's text stale. A step that applies to
several phases (`also_phases`) appears in each, marked as carried over, with its
real state; its order within a phase is its position in the file.

**When to propose a Blueprint update.** The Blueprint is stale or incomplete
whenever any of these is true; propose a new version (or ask the user first
when unsure) instead of editing records to fit it:

- **Unplaced records** exist: live Rulings, Decisions, Questions or Risks in
  `allRecords.groups.not_placed` (also reported by
  `BLUEPRINT_UNPLACED_RECORDS`). Place them on a step with a role (`settles`,
  `constrains`, `open`, `risk`) or in `record_groups` (`parked`, `principle`,
  `overtaken`).
- **Step text is stale**: a step has `stale: true` and `staleReasons` because a
  linked record changed after the step text was last confirmed (also reported by
  `BLUEPRINT_STEP_TEXT_STALE`). In the new proposal rewrite the changed step, or
  set `text_still_right: true` on the steps whose text is still right so that
  approving the new version advances the watermark and clears the mark.
- **Superseded records**: a step lists `superseded` entries naming the old and
  new ids. Update the link to the new record explicitly; never swap silently.
- **New steps emerge** from findings, decisions or a new round: add them, move
  later-stage work to `scope: later` (every `scope: later` step MUST set
  `extends` to a `scope: now` step key; a `not_needed_because` reason or a
  document pin does not substitute for it), and keep `later` steps out of the
  "Version to build first" count.
- **The user left comments** on a step or record: `methodology inbox` returns
  them after `--since` under `blueprintComments` (`{commentId, targetKind,
  targetKey, targetTitle, version, body, at, wordsId}`). Standalone comment
  words are suppressed from `answers`, while combined approval or rejection
  acts that also carry comments remain visible in `answers`. Read them and
  incorporate what they ask for in a new proposal.

**Approval is the user's act.** A proposal always waits: never tell the user it
is approved, and never record their approval without `--revision N` (matching
`proposal.seq`) and their own words (`--quote`, `--choice` with act
`approve_blueprint`/`reject_blueprint` naming that exact revision, or
`--choice-file`; anything else is `USER_WORDS_REQUIRED` / `CHOICE_MISMATCH` /
`CHOICE_TEXT_MISMATCH`, exit `7`; a missing preview is `PAGE_SHOWN_REQUIRED` and
HTTP `422`, and a version that moved meanwhile is `BLUEPRINT_NOT_PROPOSED` /
`PAGE_STALE` / `CONFLICT`).
The user can approve, reject or edit and approve a waiting proposal on the
Blueprint page in the Web UI.

**`turn check` warnings are non-blocking.** `expnote methodology turn check`
(and `discuss turn check`) reports Blueprint issues in `blueprintWarnings`,
separate from blocking `findings`: `BLUEPRINT_STEP_TEXT_STALE`,
`BLUEPRINT_UNPLACED_RECORDS` and `BLUEPRINT_PROPOSAL_WAITING` (a proposal is
waiting for the user). They never make `turn check` fail with exit `1`. A
project with no Blueprint at all gets no warnings. `inbox` reports Blueprint
comments in `blueprintComments` instead (see above). `METHODOLOGY.md` in the
export bundle renders the approved Blueprint as its first section, before the
Rulings; the Blueprint and all its versions, comments and hints travel in
`records.jsonl` and restore byte-identically.

## (n) Transcribing the user's words

The user's words are stored as the user's; a recorded statement says no more than they do. Never store your own wording as theirs.

- **`--quote`**: the sentence the user typed, verbatim, in the user's language. Not completed, not translated, not shortened, not paraphrased; a free-text answer is a quote even when it matches an option, and is never reshaped into a choice. It is stored byte for byte.
- **`--choice`** (or `--choice-file`): only for a dialog you actually showed, as JSON: `{"question": "<the question as shown>", "description": "<the dialog's text beside the question, if it had one>", "shown": [{"label": "...", "description": "...", "act": "..."}, ...], "selected": "<label picked>"}` (`selected` may be a list; `description` and `said_at` optional). `shown` lists every option exactly as shown, each with the `act` it stands for: the option label for a Decision answer, `approve`/`reject` for a Ruling text, `approve_blueprint`/`reject_blueprint` for a Blueprint proposal, `approve` for an agreement, `agree` for a term, `add` for the user's own agreement or term, `retire` (`reject` for a proposal) for retiring one, `drop`, `reopen`, `close`. The store checks the choice: the option picked stands for this act (`CHOICE_MISMATCH`, exit 7, otherwise) and a text acted on (a Ruling text, an agreement, a term with its definition) appears whole in the question or in an option's label or description (`CHOICE_TEXT_MISMATCH`, exit 7); approving a merging Ruling also names there each Ruling the merge retires (`RUL-…`, `CHOICE_TEXT_MISMATCH` otherwise). An option has the keys `label`, `description` and `act` only; another key (`recommended`, say) is refused (`USAGE_BAD_OPTION`, exit 2), not dropped, and so is a field of the wrong type (`"selected": 1`). Each selected item names one shown option and carries nothing that option was not shown with: give the label alone, or the label with the option's own description and act; a description the option did not show is `CHOICE_MISMATCH`. A choice also names the record it acts on: the dialog (its question, its description, an option's label or description) contains the record's id (`DSN-0009`, `QST-0004`, ...; whole: not touching an ASCII letter, digit, `_` or `-`, nor followed by `.` and a digit, so `DSN-00091` or `DSN-0009.5` do not name it, while `回答DSN-0009吗？` does) or its text (a Decision's question, a Question's text, a Finding's or Risk's statement, a Ruling's text; for an agreement or a term, its text or definition), otherwise `CHOICE_TEXT_MISMATCH`, exit 7, and nothing is written. A text shorter than 12 characters (spaces normalised) names nothing: show the id. A dialog that shows another id of the same kind (another `RUL-…` for a Ruling) and not the record's own is about that other record: its text does not bind, show the record's id too (a merge approval names the merging Ruling beside the Rulings it retires). Approving or rejecting a Ruling's retire text names the Ruling by its id or its text in force; the retire text alone does not, and a merge's `merged into RUL-…` names another Ruling, so there only the id binds. So a dialog reused for another Decision with the same option label does not answer it. Only `round close` needs no name: it closes the topic's open round. The choice is stored as shown: the question, the description, the options shown and the selection, a selected option's label, act and description as the dialog showed them (a selection `"  GO "` of the option `Go` is stored as `Go`).
- Exactly one of `--quote`, `--choice`, `--choice-file`: none is `USER_WORDS_REQUIRED`, two are `USAGE_BAD_OPTION`. `--agent` names you, the agent relaying them. Your own notes go in `--reasons` / `--reason` / `--note`, never in the words.

## (o) Adopting a project into the new model

`methodology adopt` is the one switch that moves a project from the old records (the topic rulings in `decisions.sqlite`, the `DQ-` questions, the topic maps, the roadmap and the main decisions) to the methodology records of section (m). It is the user's act and it is one project-level step, not one per topic.

```sh
expnote methodology adopt (--quote Q | --choice J | --choice-file F) [--topic T ...] [--agent M]
expnote methodology adopt ... --apply          # the switch; the user's words are required
```

Without `--topic` every topic of the store is adopted. The dry run (exit 4) lists the topics, the rows each old table would archive, the ids that resolve to nothing (`gaps`: rows someone removed by hand) and any document version with no stored text (`missingTexts`; adoption stops for it, `DOC_TEXTS_MISSING`, exit 5, until `methodology doc write-revisions --apply` has written its text). The choice form selects an option whose `act` is `adopt` (`CHOICE_MISMATCH`, exit 7, otherwise); a `--quote` is the user's sentence, verbatim.

With `--apply` it writes, in one transaction on both stores:

1. a backup in `<state dir>/backups/adopt-<UTC ts>/`: `annotations.sqlite`, `decisions.sqlite`, `revisions/`, `events.jsonl` and a `manifest.json` (each file's sha256, each table's row count) — written before the transaction starts, so it is the state adoption began from;
2. a `records` row, an `archive_marks` row and, for a ruling, a `decision:<scope>:<n>` alias for every row it archives: the published feedback items, the `DQ-` decisions, the methodology rulings of `decisions.sqlite`, the main decisions, the topic map nodes and the roadmap nodes. Nothing is deleted (every old table keeps its row count), drafts and draft batches stay usable, and the briefs are not archived;
3. triggers in `decisions.sqlite` that freeze the `domain='methodology'` rows against INSERT, UPDATE and DELETE; execution decisions and engineering decisions stay writable;
4. the `adoptions` row with the counts before and after, and `meta.methodology_adopted_at`.

Running it again is refused (`ALREADY_ADOPTED`, exit 5) with the counts of the first run, and writes nothing. If any step fails, both stores roll back; the backup of that attempt stays. Run it with the project's Web server stopped: an old process's writes to archived rows are refused by the triggers, but its pages are the old pages.

**After adoption:**

- The archive is read-only, also against `INSERT OR REPLACE`; `archive_marks` cannot be deleted or edited. A new `supersedes` link may point at an archived record (that is how a loaded record replaces an old ruling, section (m)); removing it changes no state, since an archived record has none.
- `show` resolves the old ids (section (m)) and names each record's successors.
- The old commands that wrote those records are retired (`RETIRED_COMMAND`, exit 2, `useInstead` in the error): `decision add|rule`, `ruling add|supersede|reword`, `relay`, `review list|delegate|confirm|flag`, `main create|edit|assign|unassign|reorder|apply`, `roadmap apply` and `ack`. `decision answer|reopen|withdraw` are retired for an old `DQ-…` id only; given a `DSN-…` id they still answer, reopen and withdraw the Decision, so they keep working after adoption. The read-only old views keep working and read the archive: `rulings`, `consensus`, `map`, `roadmap`, `main list|show` and `decision list` carry `"archived": true`.
- The old page writes are retired too (`RETIRED_ENDPOINT`): the topic map comment and rule, answering a `DQ-`, asking back, a main decision's statement, review delegation and flagging, the confirmations, a round's approval and a topic comment sent as an approval, and a decision under an annotation. The page's acts on the new records (`…/methodology/…`), its round close, its publish dialog, its reply box and its glossary buttons keep working (a reply is also `methodology reply`). The read pages (topic, document, map, project home) keep serving the archive.
- `methodology decision import --replace` and any other whole-table reload of `decisions.sqlite` refuse with `ARCHIVED` (exit 5) while frozen rows are there.
- `respond` refuses the old keys (section (n)) and `round.basis`.
- `export` without `--topic` writes the export bundle (section (p)); with `--topic` it is the old round export.
- `promote` copies the round's main documents and `METHODOLOGY.md` (sections "Roles" and (p)); the old `ROADMAP.md`, `CONSENSUS.md` and `DECISIONS.md` are not copied.

**Loading the recut records after adoption.** `methodology load FILE.yaml --apply` builds a batch of records from one YAML file: Rulings, Decisions, Questions, Risks, working agreements, project-level terms and links. It runs only on an adopted project (`NOT_ADOPTED`, exit 5, otherwise), because `supersedes`, `replaces`, `basis` and `words.migrated` point at archive records. The whole file is checked before a row is written and applied in one transaction: one bad item writes nothing. The same file again writes nothing; another file on a store that already holds a load is refused (`LOAD_ALREADY_DONE`, exit 5) unless `--allow-second-load`. The dry run (exit 4) lists `keys` (`key` -> new id) and what would be created; `--apply` writes and adds `created`/`skipped` counts.

```yaml
rulings:
  - {key: r1, set: subject, title: "…", text: "…", reason: "…", supersedes: [OLD-ID]}
decisions:
  - key: d1
    title: "…"
    question: "…"
    options: [{label: a, text: "…"}, {label: b, text: "…"}]   # a decided Decision may have one
    chosen: a                    # omit for an open Decision (two options or more)
    decided_by: user             # user | agent-default
    words:
      migrated: {archive: OLD-ID, standing: "…", said_at: "YYYY-MM-DD"}   # or quote / choice
    method_ref: "…"              # agent-default only; forbidden for user
    reasons: "…"
    provenance: "…"
    supersedes: [OLD-ID]
    depends_on: [r1]
    sources: [{kind: markdown, target: /abs/note.md}]
questions: [{key: q1, text: "…", supersedes: [OLD-ID], depends_on: [d1]}]
risks: [{key: k1, statement: "…", fallback: "…", depends_on: [d1]}]
agreements: [{text: "…", status: proposed, note: "…", replaces: [OLD-ID]}]
glossary: [{term: "…", definition: "…", aliases: ["…"], basis: OLD-ID}]
links: [[q1, depends-on, d1], {src: k1, rel: depends-on, dst: d1, note: "…"}]
```

- A Ruling is always loaded **`proposed`**, with `proposed_in` empty (it belongs to no topic); a load never approves one — the user approves its text on the page. `set` is one of `subject`, `constraints`, `main-line`, `evaluation`.
- A `decided` Decision may have a single option (old records often kept only the chosen one); an `open` one needs two or more and no `chosen`/`decided_by`/`words`/`method_ref`. `decided_by: user` needs `words`: a `migrated` standing (only here: `archive` must be an archive record; `standing` is stored verbatim and the pages show it under "Migrated standing" with a link to the archive record, never as the user's own words), a `quote` (the user's sentence) or a `choice` (a terminal dialog, checked as section (n) says; its shown option for the picked label must carry that option's own text, `CHOICE_TEXT_MISMATCH` exit 7 otherwise). `said_at` goes inside `migrated` or beside `words` (both is a usage error unless they agree) and is stored. `decided_by: agent-default` needs `method_ref` and takes no `words`. Labels are stored as one stripped line (`label: " a "`, `chosen: a` and `recommend: A` name the same option).
- Working agreements: `status: proposed` (the default) is your proposal, out of force; `status: agreed` needs the user's words (`quote`/`choice`), never your wording; a `migrated` standing is refused here (exit 2). `replaces` names archive records.
- Glossary: with `basis` (an archive record) the term is `agreed` (`agreedBy: relayed`, `basisId` that record); with `words` (`quote`/`choice`, never `migrated`) it is agreed on the user's words; with neither it is your `proposed` term, out of force until the user agrees.
- `links` and `depends_on` name a `key` of the same file (`d1`, also written `@d1`) or a record id (`DSN-0003`, `DQ-0004`); the link rules still apply (`LINK_RULE_VIOLATED`, exit 2). `supersedes` — on a record or in `links` — points at archive records only (a live record or one of this batch is refused, exit 2).
- Every Ruling, Decision, Question and Risk has a `key`; it is stored as `load:<sha256[:12]>:<key>` in `record_aliases`. Loading the same file again skips every record it made (agreements, terms, links and sources too) and returns the same ids, with `created` all zero and `skipped` counting them. The replay is keyed by the file's **full sha256** (kept in `meta` with the marker): another file that only shares the first 12 characters is refused (`CONFLICT`, exit 5) rather than skipped, and a `record_aliases` row that already names another record is a conflict too.
- A file is read like every other: a regular UTF-8 file (`USAGE_NOT_A_FILE`, `USAGE_NOT_UTF8`, `USAGE_DUPLICATE_KEY` for a key given twice in one mapping, `USAGE_UNKNOWN_KEY` for an unknown key, `USAGE_BAD_TEXT` for an unpaired surrogate), exit 2, nothing written. A mapping key that is not text, a YAML alias cycle and a `sources` field of the wrong type (`kind: null`, `anchor: [...]`, `version: "one"`) are usage errors too, before any source is read.
- No store is opened for writing before adoption is read: a project without `annotations.sqlite` is refused with nothing created. The dry run resolves `plan-material` sources against the research index as it is and never rebuilds it.

**Old commands whose behaviour changes (tell the user):** after adoption the commands listed above stop writing and answer `RETIRED_COMMAND`; `round close` and `respond` `round.close` need `quote` or `choice` and exit 7 without one; the old respond keys are refused; the confirmations and the map/roadmap/main page panels no longer accept writes; and a methodology ruling is read-only, so only the methodology commands change it.

## (p) The export bundle

`expnote methodology export-dir --set DIR --apply` keeps the bundle's directory in the store's `meta.export_dir` (not in `projects.toml`); it must lie outside the vault, the project and expnote's config and data folders (the check `discuss root` makes, a symlink by its target), and `USAGE_PATH_INSIDE_VAULT` (exit 2) refuses anything else. Without `--set` or `--clear` the command shows it; `--clear --apply` removes it; both preview without `--apply` (exit 4, `applied: false`).

`expnote methodology export [--dest DIR] --apply` writes the whole bundle to that directory, or to `--dest DIR` (also outside the vault), and `EXPORT_DIR_UNSET` (exit 5) when neither is set:

- `MANIFEST.json`: the schema version, `exportedAt`, the counts (per table and per kind of record) and the sha256 of every other file.
- `METHODOLOGY.md`: Rulings by set, Decisions by state (open, under review, the user's, the agent's under a published method), Questions, Risks, working agreements and the glossary. Each entry carries its id, status, text, the user's words and its links; a Decision the old model decided shows its standing as `Migrated: …`, never as a sentence the user wrote.
- `records.jsonl`: every row of the new model (`records`, `rulings`, `ruling_texts`, `method_decisions`, `decision_options`, `decision_answers`, `questions`, `findings`, `risks`, `source_refs`, `working_agreements`, `batch_instructions`, `doc_texts`, `adoptions`, `archive_marks`, `record_aliases`, `record_events`, `review_marks`, `links`, `user_words`), the two columns `annotation_export` does not carry (`discussion_rounds.close_words`, `glossary_terms.words_id`), and the store's own `meta` rows; one JSON object per line, sorted by table and primary key.
- `topics/<topic>/<NN>_<slug>.md`, `topics/<topic>/versions/<NN>_<slug>.v<k>.md` and `topics/<topic>/annotations.jsonl` (the topic's annotations, replies and batches with their instructions).
- `archive/archive.jsonl`: every row of the old tables, in the format `export-store` writes.

Each file is written to a `.tmp` sibling, fsync'd and renamed; files of an earlier export under `topics/` that this export does not write are removed, so the directory mirrors the store. `git` is never run: commit and push the directory yourself. The dry run lists the files, the counts and what would be removed (exit 4).

`expnote methodology restore-export DIR --apply` verifies `MANIFEST.json` and every checksum before it touches SQLite (`MANIFEST_INVALID`, `BUNDLE_INCOMPLETE`, `CHECKSUM_MISMATCH`, exit 5), refuses a target store that holds rows (`STORE_NOT_EMPTY`; the `meta` rows any store writes when it is opened do not count), builds the restored store in memory and runs `PRAGMA integrity_check` and `PRAGMA foreign_key_check` on it, then writes the rows into the target store's own file under an exclusive lock, checking again that it is empty and running the same checks before it commits (no file is swapped). Export, restore into an empty store, export again gives the same bytes. The dry run checks the same things, writes no store, and lists the rows it would insert (exit 4).

`expnote discuss export --topic <round> --dest DIR` is the old round export, unchanged; without `--topic` the command writes the bundle (`--include-annotations`, `--include-revisions` and `--force` belong to the round form, `USAGE_MISSING_OPTION` without it).

## `respond` file reference

Keys: `round {mode, note, close, quote | choice, basis}`, `cursor`, `replies [{to, body, status, refs}]`, `brief {model, body}`, `questions [{at, exact, body}]`, `relayed [{quote, about, kind, adds}]`, `decisions [{question, summary, options, link, project, answer, doc, section, doc_version}]` (`answer {option, text, quote, adds}`; `doc`/`section`/`doc_version` cite a document section as on `decision new`), `rulings [...]` (each may carry `adds`), `glossary [{term, definition, aliases, level, basis, model}]` (section (d2); with `quote` or `choice` instead of `basis` and `model`, the user's own project-level term, agreed at once), `settle [{id, status, basis}]`, `map [...]`, `roadmap {subjects, nodes}`, `ack` (`upto` or a list of ids). `records`, `links`, `answers`, `deliver` (below). The whole file is validated first on a copy and applied in one transaction: when any item fails, nothing is written. The dry run (no `--apply`) lists what would be written under `data.written` (`data.written.glossary`: each term's id and status; `records`, `links`, `answers` when the file has those keys). A file with `records`, `links`, `answers`, `deliver` or the user's words (`quote`, `choice`) names you with `respond --agent M` (or `EXPNOTE_ACTOR`). On a project adopted into the new model (section (o)) the old keys `rulings`, `decisions`, `relayed`, `settle`, `ack`, `map`, `roadmap`, `replies` and `questions`, and `round.basis`, are refused (`USAGE_RETIRED_KEY`, exit 2, nothing written), and `round.close` without `quote` or `choice` is `USER_WORDS_REQUIRED` with exit 7 (exit 5 before adoption, where the old `basis` still works).

- `records`: your acts on methodology records, in order, one kind per item: `decision: {title, question, options: [{label, text, description}], recommend, depends_on, raised_in, supersedes, allow_single}`, `question: {text, raised_in}`, `finding: {statement, grade, sources: [{kind, target, ...}], supports, contradicts, raised_in}`, `source: {rec, kind, target, ...}`, `no_consequence: {id, reason}`, `risk: {statement, fallback, depends_on}`, `ruling: {propose: {set, title, text, reason, supersedes} | amend: {id, text, reason} | retire: {id, reason}}` (proposed in the file's topic), `flag: {id, reason, source}`, `default: {id, option, method_ref, reasons}`. `raised_in` defaults to the file's topic. An item may carry `key: <name>`; a later item, link or answer names the record it made `@<name>`. `data.written.records`: `{kind, id, key}` per item (a `source` item also `sourceRef`).
- `links`: `[SRC, REL, DST]` or `{src, rel, dst, note}`; `data.written.links` lists them.
- `answers`: the user's acts, each with `quote` or `choice` (section (n)): `{decision: DSN, option, reasons}`, `{ruling: RUL, approve: true | reject: true, text_id}`, `{agreement: WA, approve: true, expected_text}`, `{glossary: TERM, agree: true, expected_version}`. `data.written.answers`: `{target, outcome, wordsId}` (outcome `decided`, `kept`, `changed`, `approved`, `rejected` or `agreed`).
- `deliver`: your deliveries of batch instructions (section (b3)), after the records: `{batch: BAT, doc: DOC, version: N, note}` (a version already published) or `{batch: BAT, records: [ID or @name …], note}`. A batch of another topic than the file's `--topic` is `BATCH_DELIVERY_MISMATCH` (exit 5). `data.written.delivered`: each batch as `inbox` shows it.

- `replies[].to`: one value or a list of values: `ANN-…` (a feedback item, an ask-back included), `relayed[i]` (words relayed in the same file), `DQ-…` (under that decision; see section (d)), `round:N` or `round:N-M` (every user item of those rounds of the topic that waits for the agent and has no agent reply; relayed words are not included). One body and optional `refs` for all; each item gets its own reply record; everything is applied or nothing is. `data.written.replies` lists every item touched, with `via` (the value that named it); a selector that names no item is refused (`ADDRESS_NOT_FOUND`). `expected_rev` is accepted only on a reply to one item; `cursor` guards a reply to several.
- `brief: {model: <your model>, body: |…}`: what you found this turn, in markdown, at most 2000 characters (`BRIEF_TOO_LONG`); math is written as in documents (`$x$`). It is stored with the round after everything else in the file, so it records the documents published since the previous brief and the decisions open at that moment. A brief is never edited: a new one becomes the latest, older ones stay listed.
- The result carries the turn check's findings as warnings (section (l)). In YAML, double-quoted strings treat backslashes as escapes (`"\times"` becomes a tab and `imes`): write LaTeX in single quotes or in a block scalar (`|`). `round.note` is the close note when `close: true`, otherwise the round's topic note.

## Generated files (do not edit; rewritten after every write)

One set per project, all in `<root>/_expnote/` (nothing is generated inside a topic folder): `ROADMAP.md` (the lanes, then "Topic maps": each topic's map with its nodes, edges and mermaid), `CONSENSUS.md` (rulings, each naming its topic or "project-wide"; headline "In force: n decisions · m ungrouped"), `DECISIONS.md` (questions, each naming its topic), `GLOSSARY.md` (once a term exists: the project-level terms, then one section per topic; agreed terms as a table of term, definition and the words it replaces, proposals listed apart as not agreed), `FEEDBACK.md` (one section per topic: its briefs, latest first, then its feedback items); with an external root also `<root>/_expnote/annotations/` (the store backup, otherwise `<project>/ops/annotations/`: `docs/<DOC-ID>.jsonl` per document, `topics/<topic>.jsonl` and `project.jsonl`; never edit or add files there), `<root>/_expnote/rulings.jsonl` (methodology rulings, which then stay out of the vault's decision log) and `<root>/_expnote/main-decisions.jsonl` (the main decisions and their members). The store backup carries every table, briefs (`discussion_briefs`) and decision threads (`decision_thread`) included, so `export-store` / `restore-store` round-trip them. (Superseded in part by the methodology design: the schema-13 methodology tables and the columns `discussion_rounds.close_words` and `glossary_terms.words_id` are not in this backup, nor are document texts (`doc_texts`; `doc write-revisions` writes them as files), and `restore-store --replace` refuses with `RESTORE_NEEDS_BUNDLE`, exit 5, once those tables hold methodology records; the methodology export bundle (section (p)) carries them, and `restore-export` restores it.) `DECISIONS.md` shows each decision's thread. `CONSENSUS.md` lists the main decisions by subject, each with its rulings, then the ungrouped rulings. On a project adopted into the new model (section (o)) these four files keep the content they had at adoption and no longer change: they are generated from the old tables, which are read-only; the new records go to the export bundle (section (p)), a separate directory. A hand edit makes the next write warn `EXPORT_FAILED` and leaves the file alone (for the store backup, an edited or unknown file stops the whole backup); repair with `expnote methodology export-store --apply --force`. Files older versions generated inside topic folders (`<topic>/_expnote/FEEDBACK.md`, `MAINLINE.md`, `CONSENSUS.md`, `DECISIONS.md`) are removed by the next export when they are expnote's own (they start with the title expnote wrote, or still match what it wrote), and an emptied `<topic>/_expnote/` with them; anything else there is left alone. `doctor` lists such leftovers as `DISCUSS_TOPIC_EXPORT_LEFTOVER`.

## Worked example (invented content)

Topic `20261201_toy` was imported (one `by user:` comment, `ANN-0001`); the user exported summary 18 (`DOC-0003`), typed `by user: why ok?` at the end of its line `Ok.` and asked you to take the comment in:

```sh
expnote methodology doc import-comments DOC-0003 --from ~/notes/18_summary.md --agent claude-opus --apply
expnote methodology read --json
# items: ANN-0001 (import, marked) and ANN-0002 "why ok?" (marked, on DOC-0003's current version); cursor 2
```

The user says in the terminal: "never overwrite an archived response, that holds for every topic." You dispatch two investigations, write the main document from the template, and publish it with them as supplements:

```sh
expnote methodology doc template
expnote methodology doc new --topic T --slug waves --title "Wave schedule" --from /tmp/schedule.md --supplement /tmp/waves.md --supplement /tmp/followup.md --agent claude-opus --apply
```

`round.yaml` (the `cursor` is the one your `read` returned):

```yaml
cursor: 2
ack: upto
relayed:
  - quote: "never overwrite an archived response, that holds for every topic"
replies:
  - to: ANN-0001
    status: answered
    refs: ["19 §2"]
    body: "The bound is derived in 19 §2."
  - to: ANN-0002
    status: answered
    refs: ["20 §Results"]
    body: "Because the bound in 19 §2 holds; see 20 §Results."
rulings:
  - title: "Never overwrite an archived response"
    decided: "No archive in this project overwrites a stored response."
    reason: "User constraint."
    basis: relayed[0]
    category: constraint
    level: project
decisions:
  - question: "Wave interval for the next survey round?"
    summary: "Wave interval"
    link: "20 §Results"
    options:
      - {label: "2 weeks", description: "matches report 19"}
      - {label: "4 weeks", description: "safer for large panels", recommended: true}
  - question: "Store timestamps with a time zone?"
    summary: "Time zones in timestamps"
    link: "20 §Results"
    options:
      - {label: "Yes", description: "sortable"}
      - {label: "No", description: "compact"}
glossary:
  - term: "wave"
    definition: "One survey round sent to the whole panel at once."
    aliases: ["batch"]
brief:
  model: claude-opus
  body: |
    Report 19 bounds late replies; 20 sums it up. Two questions for you: the
    wave interval and time zones.
```

```sh
expnote methodology respond round.yaml --apply
expnote methodology turn check          # exit 0: published, briefed, nothing unreplied
```

The user opens the page, answers `DQ-0002` by typing "does a time zone change the sort order?" and leaves. `read` lists it under `answeredDecisions`; `turn check` reports `ANSWER_NEEDS_FOLLOW_UP`. The answer is a question:

```sh
expnote methodology decision reopen DQ-0002 --reason "the answer is a question" \
  --reply "No: timestamps are sorted in UTC; the zone only changes how they are shown." --apply
```

Later the user answers `DQ-0001` in the Web UI and says "good, this round is done". `read` lists `answeredDecisions: [DQ-0001 …]` and a new cursor (here 4). `close.yaml`:

```yaml
cursor: 4
ack: upto
relayed:
  - quote: "good, this round is done"
rulings:
  - decision: DQ-0001
    title: "Wave schedule"
    category: direction
round:
  close: true
  basis: relayed[0]
  note: "wave schedule settled"
```

```sh
expnote methodology respond close.yaml --apply   # warns DECISIONS_CARRIED: DQ-0002 stays open
expnote methodology consensus
expnote methodology decision list --status all --format markdown
expnote methodology roadmap apply roadmap.yaml --apply   # the file of section (g)
expnote methodology roadmap
```

## Algorithm flow diagrams

Store topic-scoped Mermaid sources in SQLite and browse them in the topic's
Map tab. Diagram slugs are safe identifiers unique within a topic; the stable
primary key is `<topic-id>:<slug>`. Updates increment `version`, and archive
and restore are soft-delete operations. Each mutation is recorded in the
discussion event log. Active diagrams are exported to
`<discussions-root>/_expnote/DIAGRAMS.md`, including when the discussions root
is external to the vault.

```sh
expnote methodology diagram list [--topic <topic>] [--include-archived] --json
expnote methodology diagram show <slug> [--topic <topic>] --json
expnote methodology diagram set <slug> --title "Algorithm flow" \
  --file flow.mmd [--summary "..."] [--round 2] [--topic <topic>]
expnote methodology diagram set <slug> --title "Algorithm flow" --stdin --apply
expnote methodology diagram set <slug> --title "Algorithm flow" \
  --mermaid 'flowchart TD; A[Start] --> B[End]' --apply
expnote methodology diagram archive <slug> [--topic <topic>] --apply
expnote methodology diagram restore <slug> [--topic <topic>] --apply
```

`set` requires exactly one source option (`--file`, `--stdin`, or `--mermaid`).
Writes preview by default; `--apply` persists the SQLite change, audit event,
and generated Markdown export.
