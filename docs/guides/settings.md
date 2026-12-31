# Settings

The **Settings** button of the Research Web UI opens one page. Its groups follow
whose choice a setting is:

| Group | Sections |
| --- | --- |
| Personal | General, Appearance, Typography, Avatars, Defaults |
| Project | Overview, Documents, Templates, Agents, Sources |
| Integrations | Semantic search, Backup |
| Advanced / About | Custom CSS, About |

The search box finds a section by its name or by the name of a setting in it, in
English or Chinese. The Project group needs a project: without one, its sections
say so.

The **×** beside the title closes Settings and goes back to the page you opened it
from (or to the project, or home, when you came by a link). Unsaved changes in an
editor are asked about first.

## Who a setting applies to

Each section names its scope and the files that hold it.

- **This browser** — the interface language and view choices (folded sections,
  column widths). Another browser does not see them. *About > Reset view state*
  clears the view choices and keeps the language and every saved setting.
- **You (all projects, this computer)** — appearance, typography, avatars,
  Personal Defaults and the integrations. They live in the config and data homes.
- **This project** — the project's switches, templates, agent signatures and
  sources.

## Addresses

Every section has its own address, `#/settings/<group>/<section>`, for example
`#/settings/personal/typography`. The groups are `personal`, `project`,
`integrations` and `advanced`. A project section carries its project:
`#/settings/project/documents?project=ID`. The plain paths
`/research/settings/...` and `/settings/...` redirect to the same page.

## Saving

**Choices apply at once.** Mode (system, light or dark), density, home layout,
fonts and font sizes change the page as you pick them and say "Saved." A choice
that cannot be saved is reverted with a message. *Restore defaults* resets the
choices of its own section.

**Editors have Save and Cancel.** Theme colors and shape, custom CSS and research
templates preview or hold your draft until you press Save. Leaving the section,
switching project, or closing the page with unsaved changes asks first.

## Appearance, typography and theme

*Appearance* holds mode, density and the theme: a preset, plus **Colors and
shape**, edited separately for light and dark ("Edit colors for"). *Mode* chooses
which of the two you see; "Edit colors for" only chooses which one you are
editing.

*Typography* is the only font control. **Theme default** keeps the theme's own
fonts, including font values an older theme file saved; the other choices replace
them.

If a theme or your CSS makes the page unusable, open it with `?safe_theme=1`,
press `Alt+Shift+T`, or run `expnote theme reset`.

## Defaults and inheritance

*Personal > Defaults* sets, for all projects, which documents can be annotated
and edited, and the research templates new documents start from. A project
inherits them unless it sets its own.

In *Project > Documents* each switch shows the value in effect and where it comes
from:

| Badge | Meaning |
| --- | --- |
| Default | built into expnote |
| Personal | from Personal Defaults |
| This project | set for this project |
| Locked | cannot be switched (methodology documents) |

The edit switch for plans also covers an approved plan: its page then offers
**Edit as a revision**, which takes effect when you approve it on the same page.

**Reset to inherited** removes the value set at that level; it is the same as
choosing *Inherit*. The same resolution applies on the command line:
`expnote project doc-caps show`.

*Project > Templates* says whether new documents of a kind use the project's
template or the all-projects template. The kinds are the project pages (plan to
analysis) and the main documents of a methodology topic. The same page holds the project's **writing
rules**: how its documents should be written, in your words. The list starts
empty; agents get it before they write or revise.

## Backup

*Integrations > Backup* uploads your expnote data to a WebDAV server.

1. Enter the address, the account, the password and a folder. For Nutstore the
   address is `https://dav.jianguoyun.com/dav/`, the password is an app password
   (*Security options*, *Third-party apps* on its website), and the folder must exist.
2. **Save and test** saves the form and tries the connection.
3. **Back up now** uploads at once; otherwise it happens by itself once a day.

- An upload happens only while `expnote web` runs. If the computer was off when one was
  due, it follows within minutes of the next start. When nothing changed, nothing is
  uploaded; a failed one is tried again after an hour.
- The newest 3 snapshots stay on the server; each upload removes older ones. Both the
  number and how often can be changed.
- Nothing is ever downloaded by itself. If another computer uploaded in between, the page
  says so and uploads nothing. To take a backup back, run `expnote backup pull --apply`.
- The password is saved in `webdav.key` in the config home, readable only by you, and
  is not shown again. One from `~/.netrc` works as well.
- The backup is not encrypted.

## Read-only settings

The page shows these and does not change them. Each row gives the command or the
file that does; some commands are the user's own act and ask for confirmation in
an interactive terminal.

| Section | Setting | Change it with |
| --- | --- | --- |
| Overview | vault root | `expnote project rebind ID --vault-root PATH` |
| Overview | material folder, layout | `expnote project migrate-layout ID` |
| Overview | discussions root | `expnote discuss root --set DIR --project ID --apply` |
| Overview | document carrier | `expnote project carrier --project ID --to sqlite` |
| Overview | evidence and result storage | `expnote project storage ID --ev <vault\|research> --res <vault\|research>` |
| Overview | id, name, project folder, workspaces, quiet window | `projects.toml` |
| Overview | profile note | the note itself |
| Agents | agent signatures | `expnote discuss signatures --set NAME --project ID --apply` |
| Sources | export directory | `expnote discuss export-dir --set DIR --project ID --apply` |
| Sources | external source roots | `expnote project mount add ID DIR --apply` |
| Sources | run media roots | `expnote run-media add-root DIR` |
| Semantic search | enabled, provider, model, key | `semantic.toml` |
| Semantic search | index | `expnote index semantic build` |
| About | active project | `expnote project use ID` |
| About | active workspace | `expnote workspace use NAME` |
| About | config and data homes | `EXPNOTE_CONFIG_HOME`, `EXPNOTE_DATA_HOME` |

*About* also shows the version, and `expnote doctor` checks the installation. API
keys are only reported as present or not.
