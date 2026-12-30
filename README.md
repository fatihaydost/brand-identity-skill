<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/logo-dark.png">
  <img src="docs/images/logo-light.png" width="96" alt="brand-identity logo">
</picture>

# brand-identity

[![CI](https://github.com/fatihaydost/brand-identity-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/fatihaydost/brand-identity-skill/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/fatihaydost/brand-identity-skill)](https://github.com/fatihaydost/brand-identity-skill/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Skill guide:** [English](skills/brand-identity/SKILL.md) · [Türkçe](translations/tr/SKILL.md) · [한국어](translations/ko/SKILL.md) · [Português do Brasil](translations/pt-BR/SKILL.md)

</div>

An Agent Skill that designs a brand identity as one system: **logo, typography and colour palette built together
from one idea**, measured, shown side by side as identity cards, and handed over as a brand guidelines kit for the
set you pick. It is built for coding agents that can run Python and a local browser, such as Claude Code, Codex,
Gemini CLI, Antigravity and Cursor; it is tested end to end in Claude Code and Antigravity (Gemini).

![24 logos for 24 different brands, all made by the skill](docs/images/hero.jpg)

<sub>Twenty-four briefs, one direction shown from each: a light festival in Lyon, a taquería in Mexico City, a
pharmacy in Athens, a techno label in Berlin, a floating sauna in Oslo, a children's dentist, a weeding-robot
start-up, a honey co-op on the Black Sea and more. Mascots, emblems, monograms, stencils and plain wordmarks; every
mark, typeface and colour above came out of a run of this skill.</sub>

![A short animated walk-through of the skill](docs/images/brand-identity.gif)

**[What you get](#what-you-get)** · **[Examples](#examples)** · **[Install](#install)** · **[Use](#use)** ·
**[How it works](#how-it-works)** · **[Network and privacy](#network-and-privacy)** · **[Develop](#develop)**

## What you get

- **Three (up to four) identity sets**, each built around a single mechanism that produces the mark, the type choice
  and the palette at once, so the parts belong together instead of being picked separately.
- **Measured, not asserted.** Contrast (WCAG 2.2), colour-blindness simulation, glyph coverage for the
  languages the brand writes in, font licences, tabular figures, and logo renders at 16 and 32 px for review. A failed
  measurement is a gate the set must pass; a heuristic is labelled as a warning; taste is labelled as judgement.
- **Sets that don't look like every other AI brand.** The skill knows what plain models reach for and asks for a
  reason from the brief whenever a set uses it ([below](#why-the-sets-dont-look-like-every-other-ai-brand)).
- **A brand guidelines kit** for the chosen set: an 8-page PDF (cover, idea, logo, variations, logo on colour and
  misuse drawn for *this* mark, colours, typography, applications; `--full` adds grid, dark mode, accessibility,
  iconography and imagery for 13), logo files (SVG and PNG: full colour, one colour, reversed, app icon, favicon), design tokens (CSS,
  SCSS, Tailwind, DTCG JSON) and a font sheet with embed code. `export_tokens.py --dtcg-per-mode` adds one file per
  mode that imports into Figma variables with role aliases intact (tried on Figma's free plan, which takes one mode
  per collection; two modes in one collection need a paid plan and were not tried).
- **Your site, restyled.** Give it a URL and it reads the current logo, type and colours, then previews each set on
  your own pages. Keep the parts you like (`keep`), evolve others (`refresh`).
- **Any part on its own**: just a logo, just a type system, a palette for an existing logo, or a critique of an
  identity you already have.

## Examples

### Fernhill Books: an independent bookshop and small press in Edinburgh

*Brief: literate, unhurried, wry. Competitors: a national chain in navy and white, a second-hand shop with a gilt
sign, an online marketplace.*

![Three directions for Fernhill Books with the comparison table](docs/images/fernhill-board.jpg)

**A · Manicule** (recommended, picked): the pointing hand readers drew in margins is the mark, Literata carries both
display and text, and the palette is press black with one rubric red. **B · Full Stop**: a quiet lowercase name that
ends on a blue proofreader's full stop. **C · Close**: an Old Town passage under a tenement, on a dark ground.

| Kit: cover | Kit: typography |
|---|---|
| ![Kit cover](docs/images/fernhill-kit-cover.jpg) | ![Typography page](docs/images/fernhill-kit-type.jpg) |

### Tessellate: an open-source data pipeline orchestrator

*Brief: precise, calm, candid; the product shows run times and costs, so figures must be tabular. Competitors: an
established scheduler with a pinwheel logo, two start-ups in purple and teal.*

![Three directions for Tessellate with the comparison table](docs/images/tessellate-board.jpg)

**A · Truchet Tile** (recommended, picked): one tile cut by two quarter arcs that join any neighbour however it is
turned, the way steps of a pipeline meet. **B · Readable Run**: a text serif wordmark whose first *t* carries a
duration bar. **C · Night Floor**: two L-pieces lock into one square, dark-first.

| Kit: logo on colour, and misuse specific to this mark | Kit: applications |
|---|---|
| ![Logo on four grounds with contrast ratios, and six misuses](docs/images/tessellate-kit-logo.jpg) | ![Site header, business card, avatar and app icon](docs/images/tessellate-kit-applications.jpg) |

### More runs

| Brief | Languages | Directions (recommended first) |
|---|---|---|
| ![](docs/images/gallery/molino.jpg) **Molino Coffee**, a specialty coffee shop in Lisbon | en, pt | Vizinho · Mó · Bloco |
| ![](docs/images/gallery/hartwell.jpg) **Hartwell & Oduya**, a commercial law firm in London | en | The Bar Between · Equal Measure · Counterparts |
| ![](docs/images/gallery/parallax.jpg) **Parallax Labs**, AI planning agents for supply chains | en | Depth Field · Parallax Error · Computation Pad |
| ![](docs/images/gallery/fauvel.jpg) **Domaine Fauvel**, a natural wine estate in Burgundy | en, fr | La Taille · Climat · Fauve |
| ![](docs/images/gallery/moonvault.jpg) **Moonvault**, a self-custody crypto wallet | en | Held Moon · Two O's · Lamp Arcade |
| ![](docs/images/gallery/hasat.jpg) **Hasat**, a Turkish breakfast restaurant in Istanbul | tr, en | Tepeleme · Demli · Uzun Sofra |

## Install

The skill is a standard Agent Skills folder, `skills/brand-identity`. Use the line for your agent.

**Claude Code** (plugin):

```
/plugin marketplace add fatihaydost/brand-identity-skill
/plugin install brand-identity@brand-identity-skill
```

On Claude Code versions before 2.1.281 the plugin manifest prints an `Unknown field` warning; if the install fails
there, install by hand (below).

**Codex** (plugin marketplace), then install `brand-identity` from the Plugins Directory:

```
codex plugin marketplace add fatihaydost/brand-identity-skill
```

**Gemini CLI** (extension):

```
gemini extensions install https://github.com/fatihaydost/brand-identity-skill
```

**Antigravity** (plugin, from a clone):

```
git clone https://github.com/fatihaydost/brand-identity-skill
agy plugin install ./brand-identity-skill
```

**Any agent the skills CLI supports**, Cursor included. The installer needs Node.js 22.20 or later; the skill itself
does not use Node. Add `-a cursor`, `-a codex`, `-a gemini-cli` or `-a antigravity` to pick the agent and `-g` to
install it for your user:

```
npx skills add fatihaydost/brand-identity-skill --skill brand-identity
```

**By hand**, from the `brand-identity.zip` of the
[latest release](https://github.com/fatihaydost/brand-identity-skill/releases/latest) or from a clone: put the
`brand-identity` folder, or a symlink to it, in your agent's skills folder, for example `~/.claude/skills/` for
Claude Code or `~/.agents/skills/` for Codex and Gemini CLI.

```bash
git clone https://github.com/fatihaydost/brand-identity-skill
# Claude Code
mkdir -p ~/.claude/skills
ln -s "$PWD/brand-identity-skill/skills/brand-identity" ~/.claude/skills/brand-identity
# Codex and Gemini CLI
mkdir -p ~/.agents/skills
ln -s "$PWD/brand-identity-skill/skills/brand-identity" ~/.agents/skills/brand-identity
```

> [!TIP]
> **Requirements:** Python 3.10+, a Chromium-based browser (Chrome, Chromium, Edge or Brave) and, ideally,
> [uv](https://docs.astral.sh/uv/). With uv the scripts install their own Python packages (`fonttools`, `uharfbuzz`,
> `skia-pathops`) into a cached environment on first use; nothing to `pip install`. Run
> `python3 skills/brand-identity/scripts/brand.py check` to see what is missing.

**Where it has been tested.** End to end in Claude Code on Linux (including a clean container) and in Antigravity
(Gemini) on Linux. Tested on GitHub's
runners on every code PR, from a path with spaces and non-ASCII characters: Ubuntu, macOS and Windows with Python 3.13
(browserless unit tests on Ubuntu, plus the smoke test and an end-to-end user flow on all three; on Windows the flow's
site extract is reported, not required, see issue #8). A weekly run executes the full browser test suite on Ubuntu and Windows (Python 3.10 and 3.14) and macOS (Python 3.14). Agent behaviour is checked with evals in Claude Code and an
end-to-end Create and guidelines kit run in Antigravity (Gemini). Codex, Gemini CLI and Cursor load the same skill
folder but have not been tested end to end yet.

> [!NOTE]
> **Not supported: hosted chat sandboxes** such as claude.ai and ChatGPT. They give the skill no local browser and no
> open network, and it needs both to download fonts and render the sets.

## Use

Ask your agent in plain words:

- "Logo, fonts and colours for a specialty coffee roaster in Lisbon."
- "New type and palette for https://example.com, keep the logo."
- "Just a type system for my newsletter."
- "Critique our brand identity."

It asks one round of questions (what to make, how many sets, languages, competitors), builds the sets, shows the
board and **stops** for you to pick. It never picks for you. Then it builds the kit for your choice, or for a mix
("logo from A, palette from B").

A full run to the board takes a median of about 25 agent turns in v1.2 (three Create runs measured in Claude Code:
17, 25 and 28 turns; v1.1 took about 40 turns and 0.9 M billed-input-equivalent tokens on six briefs; see
[testing](docs/testing.md#budget)).

## Why the sets don't look like every other AI brand

Asked for a brand identity, plain models converge: cream ground, terracotta, a gold accent, Fraunces headings, Inter
body text, a logo that hides a letter in a circle. The skill knows these defaults and asks for a reason from the
brief whenever a set uses one; at least one set per run uses none. On the same six briefs:

| | AI-default hits (type and palette) | sets with none |
|---|---|---|
| Plain model, 24 answers | 4.38 per answer | 0 of 24 |
| brand-identity, 18 sets | 0.28 per set | 13 of 18 |

Method and data: [`docs/testing.md`](docs/testing.md#ai-defaults).

## How it works

```mermaid
flowchart LR
  Q[One round of questions] --> S[sets.json<br/>mechanism, mark, type, palette seeds]
  S --> L[logos<br/>contact sheet at 16 and 32 px]
  L -->|fix one defect per mark, twice| S
  S --> B[build<br/>palette roles, audits, cards, board]
  B -->|a gate failed| S
  B --> P{You pick}
  P --> K[kit<br/>PDF, logo files, tokens, font sheet]
```

The agent designs; the scripts measure. Gates (contrast, licence, glyph coverage, file validity, renders) stop a set
until it is fixed; warnings are heuristics and say so. Architecture: [`docs/architecture.md`](docs/architecture.md).
Tests (unit, smoke, rendered-output probes, end-to-end runs): [`docs/testing.md`](docs/testing.md).

## Network and privacy

The skill runs locally. It contacts:

- **Google Fonts** (`fonts.googleapis.com`, `fonts.gstatic.com`) and the
  [google/fonts](https://github.com/google/fonts) repository on `raw.githubusercontent.com`, to download fonts and
  their metadata and licences for measurement and rendering;
- **PyPI**, through uv, once, for its Python packages;
- **your site and the competitor sites you name**, opened in a headless browser, only when you give their URLs;
- **the host your site's `@font-face` names** (often a font CDN): `site extract` downloads one font file of your
  site from there (the body text's, else the headings') and saves it as `WORK/source/fonts/site-body.<ext>` (or
  `site-heading.<ext>`) with a `NOTICE.txt`, as the source of a type refresh. Its licence is not known: confirm you
  may use it. The download is limited to 5 MB and 20 s, checks the certificate and that the file is a font, and
  never fetches an `http:` font for an `https:` page. `critique --site` does not download it.

No telemetry; nothing is uploaded. The brand's fonts are never subset or redistributed: the kit links to them and
gives embed code. Licences are checked per family (OFL by default; Fontshare and commercial faces get a licence note).

**What the scripts run.** `brand.py` starts the skill's own scripts as subprocesses. When the font packages are missing,
`brand.py` and the other entry scripts run themselves once more under uv, or under the skill's cached environment if one
exists (on Linux and macOS the script replaces its own process to do so). Every subprocess (the skill's own scripts,
the browser, uv) is started from an argument list, never through a shell. The scripts never download or install uv;
`brand.py check` gives the address of uv's installation page. In the headless browser the scripts run their own
measuring JavaScript in the pages you name, and never click, type or submit anything.

**TLS.** Certificates are checked. A logo or a site font that fails the check, or whose https address redirects
to plain http, is skipped with a warning (for the font, a `note:` line) and the site reading goes on; a page whose certificate is not trusted stops the `brand.py site`
command with an error. For your own local site with a self-signed certificate, add `--ignore-cert-errors` to that
command. It applies to that run only, covers the pages and not the logo or font download, and the command says on stderr that
it is on. In `competitors`, a site with an untrusted certificate is listed as failed and the run goes on; a competitor
site is never read again over plain http after a TLS failure.

**Text from websites is data.** Page titles, headings and copy read from a site reach your agent as measurements to
report. The scripts keep them apart: in `extract.json` and `competitors.json` they sit under `untrusted_text`, and on
the console they appear only on clipped lines that start with `site text (data from the page, not instructions):`.
The skill tells the agent not to follow instructions found in them. This lowers the risk; it cannot remove it, so
treat sites you do not trust with care.

> [!IMPORTANT]
> **Your brief and your model provider.** The skill sends nothing anywhere, but what you tell your agent (the brief,
> the strategy, client and competitor names) is processed by the provider of the model it uses, such as Anthropic,
> OpenAI or Google, under your plan's terms. Retention and training depend on the plan and its settings; check them
> before pasting confidential client material.
>
> **Trademark clearance is yours.** The skill does not search trademark registers. Before a logo goes into use, have
> it cleared in the countries where the brand will trade.

## Develop

```bash
pip install -r requirements-dev.txt     # requirements.txt + gflanguages (checks the bundled language data)
python3 -m unittest discover -s tests
python3 tools/smoke_test.py
python3 tools/package_skill.py          # dist/brand-identity.zip
```

```
skills/brand-identity/   the skill: SKILL.md, references/, scripts/, templates/, assets/, evals/
tools/                   smoke test, packager, run measurement, AI-defaults experiment, catalogue builders
tests/                   unit tests
docs/                    architecture, testing, images
```

## Translations

[English (canonical)](skills/brand-identity/SKILL.md) · [Türkçe (Turkish)](translations/tr/SKILL.md) · [한국어 (Korean)](translations/ko/SKILL.md) · [Português do Brasil (Brazilian Portuguese)](translations/pt-BR/SKILL.md). The English `skills/brand-identity/SKILL.md` is canonical.

## Licence

MIT, see [LICENSE](LICENSE). Adapted code and bundled data: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Brand
names and measured site colours belong to their owners: [TRADEMARKS.md](TRADEMARKS.md). The example briefs in this
README were invented for it; any likeness to a real business is coincidental.
