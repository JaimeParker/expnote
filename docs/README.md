# Build and publish the docs

The site is built with Sphinx from `docs/conf.py` and is published on Read the
Docs in English and Simplified Chinese from the same project.

## Build it locally

Use Python 3.12, the version Read the Docs uses. Run from the repository root:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r docs/requirements.txt
python -m sphinx -W -n --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html`. `-W` makes warnings fatal and `-n` runs in
nitpicky mode, which is exactly what the published build does, so a local build
that passes will pass on Read the Docs.

The examples in the guides and tutorials call the CLI. Install it into the same
environment if you want to run them:

```bash
python -m pip install -e ".[research]"
```

Sphinx itself only needs `docs/requirements.txt`; the CLI packages are not part
of the docs build.

## The site map

Every page below exists twice, once in English under `docs/` and once in
Simplified Chinese under `docs/zh/`, at the same relative path:

The English sidebar is grouped by the two functions (see `docs/index.rst`):

| Section / sidebar group | Pages |
| --- | --- |
| `start/` (Getting started) | `install`, `mental-model` (retitled "Overview: the two functions"), `quickstart`, `live-demo`, `faq` |
| `runs/` (Function 1 hub) | `index` |
| `sop/` (Function 2 hub) | `index` |
| `concepts/` | `index` (How it works); Function 1: `run-registry`; Function 2: `research-loop`, `blueprint`, `documents-and-rounds`, `methodology-records`, `glossary-terms`, `annotations`, `evidence-result-analysis`; cross-cutting: `authorship`, `records-and-stores`, `state-machines` |
| `tutorials/` | `index`, `experiments`, `research`, `research-next-cycle`, `agent-round`, `migrate-from-obsidian` |
| `guides/` | `index`, `web-ui-runs`, `web-ui-research`, `run-templates`, `run-templates-extending`, `agent-protocol`, `backup-and-restore`, `upgrade-and-rollback`, `collection-rename`, `doc-links`, `troubleshooting` |
| `reference/` | `index`, `cli`, `json-envelope`, `errors-and-exit-codes`, `storage-layout`, `env-vars`, `glossary` |
| `templates/` | `training-record-example`, `plan-exec-evidence-result` |

Three English pages have no Chinese counterpart, on purpose:

- `research-vault.md` (compatibility hub for the historical guide)
- `agent-quickstart.md` (compatibility hub)
- `guides/discussion-agent-guide.md` (long-form protocol reference for agents)

They are listed in the English `Reference` toctree so the build never reports
`toc.not_included`.

`docs/design/` holds local design notes. It is excluded from the build.

## The two languages are two roots

The English and Chinese trees must never appear in each other's sidebar, so:

- `docs/index.rst` does **not** list `zh/index` in any toctree. It links to the
  Chinese landing page as a plain hyperlink.
- `docs/zh/index.rst` starts with `:orphan:` and owns a hidden toctree of only
  Chinese pages, with Chinese captions. It is a second, independent root.

Sphinx builds one toctree from `root_doc`, so a per-page hook in
`docs/conf.py` (`chinese_sidebar_toctree`) renders a Chinese page's sidebar from
`zh/index` instead. English pages keep the English tree. If you rename
`docs/zh/index.rst`, update `chinese_root` in `docs/conf.py` too.

Search is configured for Chinese (`html_search_language = "zh"`), which stems
English words and segments Chinese ones.

## Rules for a new page

1. Add the English page and its Chinese mirror in the same change. Keep the two
   the same length and the same structure: a translation, not a summary.
2. Use `{doc}` for internal links, and link within your own language
   (`../concepts/authorship`, not the English page from a Chinese page). The one
   exception is the three English-only pages above, which are referenced by
   absolute doc name.
3. Prefix every MyST target label with its language: `(en-quickstart)=` in
   English, `(zh-quickstart)=` in Chinese. Sphinx aborts on a duplicate label, and
   the parity check reports it before the build does.
4. Keep code blocks runnable. Avoid unescaped single quotes inside `'...'` in a
   `bash` block; use double-quoted strings for arguments with quotes in them.
5. Do not put product data in the docs: no real project or topic names, no
   paper titles you do not have permission to quote, no host names, IPs, ports,
   usernames or cluster paths. Every number in a tutorial comes from the
   built-in sample, which is synthetic and labelled as such.
6. Run the checks below before you open a pull request.

## Check the mirror and the labels

```bash
python docs/scripts/check_parity.py
```

It checks that every published page has a mirror in the other language (except
the three English-only pages), that no page exists in only one language, and
that no target label is defined twice — in one language or across both. It exits
0 when the trees mirror and 1 otherwise, and `--json` prints the same report for
a script.

This repository also has a README and `AGENTS.md` describing the code; the docs
themselves are what a user reads first.

## Publish on Read the Docs

1. Push the documentation changes to the GitHub repository's default branch.
2. Sign in to [Read the Docs Community](https://app.readthedocs.org/), connect
   GitHub, and add the `JaimeParker/expnote` project.
3. Open **Builds**. Check the `latest` build for `main`, or start it from the
   dashboard if needed. `.readthedocs.yaml` selects `docs/conf.py`, installs
   `docs/requirements.txt`, and makes Sphinx warnings fail the build.
4. Open the published homepage from the dashboard. Follow **简体中文** to the
   Chinese landing page, check that each Chinese page's sidebar shows only
   Chinese sections, and check that the language switch in the sidebar returns
   you to the matching page.

See [Adding a documentation project](https://docs.readthedocs.com/platform/stable/intro/add-project.html)
and the [configuration reference](https://docs.readthedocs.com/platform/stable/config-file/v2.html).
