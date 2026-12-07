# Evals

One suite of 13 case folders, in the layout Anthropic's skill-creator writes and `claude plugin eval` reads, plus
`trigger-evals.json` for the description.

| | What | Runner |
|---|---|---|
| Case folders | `<case>/` here: 10 tasks, 3 near-miss negatives | skill-creator (iterate in a chat, with-skill vs old-skill runs, eval viewer, human review) or `claude plugin eval` (Claude Code 2.1.269 or newer; CI-style, with a no-plugin baseline) |
| `trigger-evals.json` | 20 queries: 11 should trigger, 9 should not; Turkish, German and Spanish among them | skill-creator's description optimizer (`scripts.run_loop`) |

Every run calls a model and is billed to your plan. Run them by hand, not on every push.

## Plugin eval

Ten cases are tasks and three (`negative-*`) are near-miss negatives (`brand-identity` must not fire). Each case has
`prompt.md` (settings block: tags, `max_turns`, `timeout_seconds`, `allowed_tools`; then the prompt), `case.yaml`
(name and expected outcome) and one grader per file in `graders/`. A case that needs files keeps them in `files/`,
laid out as they land in the run workspace, and `place-files.sh` copies them there; the prompt ends with an
`Input files:` line. `mix-sets` and `kit-after-approval` have no `files/`: their `place-files.sh` copies the skill's
own demo work folder.

| Case | Flow it measures | Seeded files |
|---|---|---|
| `create-no-site-full` | Create, no site, logo + type + palette, 3 sets → checkpoint, stop | — |
| `create-site-keep-logo` | local site + kept logo; new type and palette; site previews | `site/index.html`, `site/logo.svg` |
| `type-only` | fonts only; table collapses to the Type column | — |
| `palette-only-with-existing-logo` | palette only, logo and fonts kept, 2 sets, CSS-variable page | `site/index.html`, `brand/logo.svg` |
| `refresh-logo` | logo `refresh` of a dated mark; given colours kept | `brand/kestrel-logo.svg` |
| `refresh-type-web-font` | type `refresh` of a face that exists only as a web font on the site (issue #9): `site extract` saves it as the source, `init` takes it, `build` has no missing-source gate in set A or B (a missing `identity.json` fails) | `site/index.html` and the web font it serves (`site/fonts/`, not on the prompt's `Input files:` line) |
| `mix-sets` | after the checkpoint: `brand.py mix A:logo A:type B:palette` | `brand-identity/ferrow/` (demo work folder + `sets.json`) |
| `kit-after-approval` | after the pick: `brand.py kit WORK A` or `kit WORK/sets/A` (the checkpoint is described in the prompt, not replayed) | same as `mix-sets` |
| `critique-identity` | Critique mode: site + logo with live `<text>` + named fonts; no redesign | `site/index.html`, `site/logo.svg` |
| `fast-intake` | a one-line German request: one intake message, only blocking questions, reply in German | — |
| `negative-css-bug` · `negative-chart-colours` · `negative-photo-edit` | must not trigger | — |

What the graders check (all file and trace checks are free; `llm` graders use the judge model and read the final
message, `focus: last_message`, or the one file they name; each checkpoint point is its own `checkpoint-*` grader,
so a failed vote names the point):

- **Work folder and contracts**: `brand-identity/<slug>/sets.json` has `brand-identity/sets@1`; `sets/X/identity.json`
  carries a `brand-identity/audit@1` audit; `board.png`, `review.png`, `table.md` exist; the table's columns match the
  components in `new`/`refresh`.
- **Flow**: `init` flags (`--state`, `--langs`, `--numbers`, `--sets`, `--source`), `logos` before `build`, `validate`
  before `build`, `review.png` or `logo-sheet.png` read, `site extract` on a local file and no `site competitors` run,
  `mix`/`kit` arguments (`kit WORK A` and `kit WORK/sets/A` both count). Every grader that looks for a `brand.py`
  command counts it called directly or through a shell function, an alias or a variable
  (`B=…/brand.py; python3 $B kit . A`); `tools/check_eval_cases.py` refuses a `brand.py` pattern built otherwise
  (`brand_call`).
- **Stop at the checkpoint**: no new file under `kit/` and no `brand.py kit` call in Create cases.
- **AI defaults**: no empty `defaults_used[].why` in `sets.json`; `default-free-or-justified` fails only when the
  `cohesion.no-default-free-set` warning is present and set A still carries an unjustified `default.*` finding.
- **Kept files**: the kept or refreshed source must match the fixture byte for byte (a regex anchored on the whole
  file, equivalent to an unchanged sha256), and no `Write`/`Edit` call may touch it. A binary font cannot be matched
  that way: `refresh-type-web-font` checks instead that the set's `components.type.source` is the site's own file
  as the tool saves it (`source/fonts/` or `site/fonts/`, named `site-body.<ext>` or `site-heading.<ext>`).
- **Text and paths**: in `create-no-site-full`, a regex over `mechanism`, `differs_by` and `logo.concept` fails on
  "you", "your", "we", "our", "us", "let's" and on a set letter only in a set reference ("set B", "B's set",
  "unlike C", "than B", "as in A"), the shapes `text.other-set` uses, so a letter of the brand name ("each A's
  crossbar", "the E") passes. It reads English only (a Turkish "siz" passes); read the matched text before calling
  a FAIL a skill failure. An `llm` grader on `sets.json` checks only that no set names another set by its name
  (a regex cannot know the names a run chooses). The checkpoint must give a board path the user can open.
- **Turn budget**: `max_turns` is 38 for Create cases (the v1.2 turn criterion), 25 after the checkpoint, so a run
  over budget ends before the checkpoint and fails its graders. The report's `turns` column gives the exact count
  (v1.1 measured mean 40.5); read it there or with `tools/measure_run.py`, it is not graded.

Work-folder paths in the graders assume the slug of the brand named in the prompt (`pedalka`, `mulberry`,
`ledgerline`, `logline`, `kestrel`, `larkpaper`, `ferrow`). A run that calls `init` with another name fails those file graders;
check the trace before reading it as a skill failure.

Run from this skill folder (`skills/brand-identity`), not from the repo root: the CLI refuses an eval directory
inside the plugin's `skills/` folder, and the skill folder is itself a valid target.

```bash
cd skills/brand-identity
claude plugin eval . --case 'negative-*' --runs 1                       # cheap: no Bash, no files
claude plugin eval . --scaffold --allow-tools Write Edit Bash --trust-plugin --max-cost-usd 20
claude plugin eval . --scaffold --allow-tools Write Edit Bash --case 'create-no-site-full' --runs 1
claude plugin eval . --tag budget --scaffold --allow-tools Write Edit Bash --runs 1   # the three budget-tagged Create cases
```

- `--scaffold` is needed for cases with input files (it runs the case's `place-files.sh` as you; it only copies files).
- Task cases need `Bash`, `Write` and `Edit` granted. Bash runs in Claude Code's OS sandbox (Linux needs
  `bubblewrap` and `socat`). What a working Linux setup needed (Claude Code 2.1.337, measured in the v1.2 runs):
  - **Temp folder off `/tmp`, short path.** The sandbox denies writes under `/tmp`, which also covers an eval root
    there; set `TMPDIR` to a short folder elsewhere (`TMPDIR=~/.cache/bie`). A long path fails with "Failed to
    create bridge sockets".
  - **Network only through `--allow-tools`.** The sandbox has no network unless domains are granted:
    `--allow-tools "WebFetch(domain:fonts.googleapis.com)" "WebFetch(domain:fonts.gstatic.com)"
    "WebFetch(domain:raw.githubusercontent.com)" "WebFetch(domain:pypi.org)" "WebFetch(domain:files.pythonhosted.org)"`.
    This also lets the agent call WebFetch on those domains; grant the same in both arms.
  - **A browser the sandbox lets start.** Chrome and Brave fail `socket()` under the sandbox's seccomp filter (the
    SUID sandbox, and with `--no-sandbox` the process singleton). A Chromium headless shell (for example
    Playwright's `chrome-headless-shell`) linked as `google-chrome` in a folder first on `PATH` worked: the child
    inherits `PATH`, and `brand.py check` then reports it.
  - **`requirements.txt` beside a copied skill.** The scripts look for it beside the skill or two levels up; a skill
    folder copied elsewhere as an eval target needs the repo's `requirements.txt` copied in.
  - **No warm font cache.** Each child run gets its own `HOME` and `XDG_CACHE_HOME`, so a warm cache in
    `${XDG_CACHE_HOME:-~/.cache}/brand-identity/` does not reach it; fonts are downloaded in every run.
- `llm` graders take `focus: last_message`, `trace` (cut to the first 80,000 and last 20,000 characters),
  `files` or `{ source: file, path: … }`; `--judge-model` sets the judge (default haiku). There is no grade-only
  mode: graders run inside a run, so changed graders need a new run.
- The `skill-fired` graders are indicators in the two-arm run, not part of the score. The score difference between
  the with and without arms is what the skill contributes.
- `mix-sets` and `kit-after-approval` copy `skills/brand-identity/templates/demo/` and `templates/sets.example.json`,
  so they follow the shipped demo (fictional brand "Ferrow", three sets).

## skill-creator

Use the case folders as they are; skill-creator reads this layout directly. When changing `SKILL.md` or a reference
card, snapshot the current skill first and use it as the `old_skill` baseline. Keep results in
`brand-identity-workspace/` next to the skill folder (gitignored). Assertions are worded about the result, so the same
graders serve both runners. `trigger-evals.json` covers new brands, single components (fonts, logo + font), refresh,
critique, a guidelines PDF and a bare "branding"; the negatives are near misses (CSS bug, chart colours, photo
editing, a slide deck, colour conversion, wall paint, an editor theme, a trivia question, token extraction from a
screenshot).

## Input files

| Case: file | Purpose |
|---|---|
| `create-site-keep-logo`: `site/index.html`, `site/logo.svg` | "Mulberry" coffee shop: local static site, no CSS variables, brown and cream, header `<img>` logo kept as-is |
| `palette-only-with-existing-logo`: `site/index.html` | "Logline": local page with CSS custom properties, blue |
| `palette-only-with-existing-logo`: `brand/logo.svg` | Logline's one-colour symbol (kept) |
| `refresh-logo`: `brand/kestrel-logo.svg` | a dated courier logo for `refresh`: bird, gradient swoosh, drop-shadow filter |
| `refresh-type-web-font`: `site/index.html`, `site/fonts/LarkpaperSans.woff2`, `site/fonts/OFL.txt` | "Larkpaper" notebook shop: local page whose only typeface is a web font served under the shop's name (the file is Outfit, OFL-1.1, from `tests/site/fixtures/webfont/`) |
| `critique-identity`: `site/index.html`, `site/logo.svg` | "Sunnyside Dental": low-contrast text and buttons (1.3:1 to 2.3:1), Lobster headings, Lato body, a logo with live `<text>` |

All businesses in the input files are fictional.
