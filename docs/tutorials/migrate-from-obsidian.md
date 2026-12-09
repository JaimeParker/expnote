(en-tutorial-migrate-from-obsidian)=

# Migrate from Obsidian

This is an **optional path for users who already have Obsidian notes or a
legacy expnote vault** (hand-written plans, evidence pages, results,
deviation tables, and maybe an old discussion folder). Brand-new projects do
not need it: start with the standard Research tutorial ({doc}`research`),
which works in any plain local folder with no Obsidian app and no
`.obsidian/` folder.

Three different jobs are often confused, and this page keeps them apart:

- **Using existing Obsidian notes as-is** — if your notes already match the
  current schema, simply bind that plain local Markdown folder as a project
  (Step 0). The folder flagged by `--vault-root` can optionally be an
  Obsidian vault; it does not have to be one.
- **Legacy expnote schema migration (`expnote migrate`)** — the mechanical
  pipeline in Steps 1–5, a legacy compatibility path for material an older
  expnote already managed, bringing it to the current schema.
- **Importing an existing discussion folder (`methodology import`)** —
  Step 7, for old discussion topics that live in a folder rather than in the
  store. It has no dependency on Obsidian.

Nothing you authored is rewritten outside the blocks expnote manages; your
prose stays yours.

**Audience:** users with an existing Obsidian vault, a legacy expnote
project, or a pre-adoption discussion project. Brand-new projects should use
{doc}`research` instead.
**Time:** 5–10 minutes to run the sequence; the review of the profile note takes
as long as you need.

```{warning}
Run the sequence on a copy first, or trust the backup step. `migrate backup`
writes a `tar.gz` of everything the migration may touch and runs a restore test
against it. The mechanical `expnote migrate` pipeline is a legacy compatibility
path for matching expnote material, and the tested-backup gate is enforced
specifically by `migrate apply` (`MIGRATION_NO_BACKUP` without a tested backup)
— still back up first, before any step can write.
```

## Step 0 — Bind the vault folder

A project is a folder inside the research root plus a profile note. Here
`--vault-root` names a plain local Markdown root, which can optionally be an
Obsidian vault. If expnote does not know the folder yet:

```bash
expnote project init --project-dir "<vault>/Research/<project>" \
  --id <id> --name "<project name>" --workspace <workspace> --apply
```

`project init` previews by default and needs `--apply` to write. It can reuse
an existing valid profile note found in (or passed with `--profile-note`) the
project folder. `--images-dir` defaults from that profile when one exists;
when it cannot be inferred, `--images-dir` is required. Pass
`--vault-root <root>` when the project folder and the figures folder are
siblings under a shared plain local root — as in
`--vault-root <root> --project-dir <root>/project --images-dir <root>/images`.
`--profile-note` also defaults from the folder and profile; pass it when your
layout differs.

If a profile note already exists and you want to bind it as-is, use
`expnote project register --vault-root … --project-dir … --images-dir …
--profile-note …` instead. `project register` takes an existing profile and
writes the registration directly — it has **no `--apply` option** (and no dry
run). Afterwards `expnote project list` shows what is bound.

## Step 1 — Back up

```console
$ expnote migrate backup --project <id> --out ~/backups/<id>
backup dir  /home/you/backups/<id>
members     3 files (2960 bytes), 0 empty dirs
projection  (none)
outside     (none)
dry-run: nothing written. To apply:
  expnote migrate backup --project <id> --out /home/you/backups/<id> --apply
```

Apply it. The backup holds every file the migration may touch — the
project folder, the legacy projection folder, `.obsidian/` *if present*, the
templates folder, and the notes outside the project that link into it — with a
manifest and a restore test that proves each file reads back with the same
hash. Keep it until the migration is verified;
{doc}`../guides/backup-and-restore` explains what each part covers.

## Step 2 — Write the profile note

The profile note is the project's configuration: frontmatter for ids, folders,
names, metadata rules, and the decision prefix. `migrate profile` writes the
embedded profile note and is pinned to that embedded profile's project ID
(`mockid` in current builds): registering the project under any other id makes
it refuse with `PROFILE_ID_MISMATCH`. It replaces a scaffolded (generic)
profile, and it can replace a hand-edited profile only with `--replace`.

```bash
expnote migrate profile --project <id> --apply
```

Review the note it writes before you continue. This is your file: adjust the id
regexes, the deviation columns, and the folder names to match how you actually
work. If a hand-edited profile is already there, the command refuses without
`--replace`; read it first, then decide.

Do not skip this step to save time. The next steps read constants from the
profile, and running them early fails:

```console
$ expnote migrate plan --project <id>
PROFILE_NOT_MIGRATION_READY: the profile note does not carry the legacy.* and forbidden.* constants the migration reads (is it still the generic scaffold?)
  try: expnote migrate profile --apply, then review the note
```

## Step 3 — Plan the mechanical steps

```bash
expnote migrate plan --project <id>
```

`plan` works out every mechanical change and writes the review tables. It writes
nothing into the vault, so it is safe to run as often as you like. Read the plan:
it lists the notes that gain frontmatter, the names that change, the links that
are rewritten, and the notes it will not touch.

## Step 4 — Apply, one step at a time

Every `migrate apply` is a dry run unless you pass `--apply`, and every step is
idempotent. The steps have numbers and names:

```bash
expnote migrate apply --step 1 --project <id>          # preview
expnote migrate apply --step 1 --project <id> --apply  # write
```

| Steps | Names | What they do |
|---|---|---|
| 1–2 | `schema`, `decisions` | frontmatter to schema 3, decision ids and links |
| 3–4 | `hub`, `view` | the project hub and its index view |
| 5–6 | `types`, `exec` | note types, execution plans and their stages |
| 7–8 | `runlinks`, `projection` | run links, legacy projections |
| 9–10 | `rename`, `templates` | file names, note templates |

`--step all` runs the whole sequence in one pass. `--no-quiet` skips the quiet
window after a file edit; use it only when you are away from the editor, because
it assumes no one else is writing.

## Step 5 — Verify

```console
$ expnote migrate verify --project <id>
```

`verify` prints a pass/fail table of the machine-checkable gates. Some rows wait
for your judgement (for example the final result of a plan); `--strict` counts
those as failures too, so a clean `--strict` run means nothing is left for a
person to decide. Fix what fails, re-run the step, and verify again.

`expnote check --project <id>` is the other half: it reads every note and reports
structural problems with stable codes. A WARN line is advice; a FAIL line is a
note that does not parse or a link that does not resolve.

Optional cleanup removes the legacy projection folder, previews, and empty
dot-directories that the migration left behind:

```bash
expnote migrate cleanup --project <id> --apply
```

## Step 6 — Move to the split layout (optional)

A vault-layout project keeps evidence, results, and ops notes next to your plans.
The **split layout** keeps your authored notes in the vault and moves the
mechanical material into the project's own research directory.

```bash
expnote project migrate-layout <id>
```

The dry run prints the plan as JSON and exits `4`: `moves` (source, target, note
id, sha256), `rewrite` (notes whose links change), `states` (each note and its
status), `conflicts`, and a `planHash`. Review it, then apply that exact plan:

```bash
expnote project migrate-layout <id> --expect <planHash> --apply
```

`--expect` makes the apply refuse with `MIGRATION_CHANGED` if anything changed
between the preview you read and the write. `--manifest` supplies a JSON file of
folders to retain and a base URL for rewritten links. If the move is interrupted,
`expnote project restore-layout <id> --apply` restores the verified backup.
Afterwards `expnote project storage <id>` shows where evidence (`--ev`) and
results (`--res`) live, and can move one back into the vault.

## Step 7 — Adopt the methodology model (optional)

A project that predates the methodology model keeps working as it is: its old
discussion records and `DQ-` decisions stay readable and writable. Adoption is
the **user's** one-time, project-wide switch to Rulings, Decisions, Questions,
Findings, and Risks. Stop the Web server first.

```bash
expnote methodology adopt --project <id> \
  --quote "<your sentence: move this project to the methodology model>" \
  --agent <your model>
```

The dry run lists the topics, the rows it would archive, and any document version
with no stored text. Re-read it, then add `--apply`. It writes a backup under the
project's state directory (`backups/adopt-<UTC>/`), archives the old records as
read-only, and retires the old write commands. Nothing is deleted, and a second
run is refused with `ALREADY_ADOPTED`.

After adoption, add the first batch of recut records from one YAML file. A Ruling
is always loaded as **proposed**: only you can put it in force.

```bash
expnote methodology load ./records.yaml --project <id> --agent <your model>      # preview, exit 4
expnote methodology load ./records.yaml --project <id> --agent <your model> --apply
```

The same file loaded twice writes nothing the second time; a different file on a
store that already holds a load is refused (`LOAD_ALREADY_DONE`) unless you ask
for `--allow-second-load`. The file format is in
{doc}`../guides/discussion-agent-guide`.

If your old discussion topics live in a folder rather than in the store, import
one folder at a time. Preview first — without `--apply` the import is only a
dry-run plan (exit 4) that writes nothing — then apply the same command with
`--apply`; applying is lossless and atomic. `--topic` sets the target topic
ID, creating that topic if it does not exist yet or targeting the existing one
(omit it to use the source folder's name). Each document file must be named
`NN_slug.md` (or `NN-M_slug.md`), or be covered by a complete `--map` entry
(`seq`, `kind`, `round`). A folder already sitting directly under the
discussions root, with its folder name as the topic id, is adopted in place;
a folder from elsewhere is copied into the discussions root under that topic.
The import works on plain Markdown folders and has no dependency on Obsidian:

```bash
expnote methodology import ~/discussions/<topic-folder> --topic <topic id>
expnote methodology import ~/discussions/<topic-folder> --topic <topic id> --apply
```

## Rollback

- Before schema 3: restore the `tar.gz` from Step 1.
- After the split-layout move: `expnote project restore-layout <id> --apply`.
- After adoption: the `backups/adopt-<UTC>/` folder holds both stores, the
  revisions, and the audit file. Stop the server and every expnote process before
  restoring anything.
- The schema migration keeps a `.v12.bak` / `.v13.bak` beside the store as it
  steps forward.

{doc}`../guides/upgrade-and-rollback` is the authoritative procedure, including
what is lost when you go back and what is kept. {doc}`../guides/troubleshooting`
lists the codes above with their remedies, and
{doc}`../reference/storage-layout` shows where every store and backup lives.

## Where to read more

- {doc}`research` — the loop this material now feeds.
- {doc}`../guides/backup-and-restore` — the bundle for the methodology store.
- {doc}`../reference/cli` — every command and option used here.
- {doc}`../concepts/state-machines` — plan and record states after the move.
