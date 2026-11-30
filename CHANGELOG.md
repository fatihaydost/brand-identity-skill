# Changelog

## Unreleased

- **uv install hint:** when uv is missing, the scripts print the address of uv's installation page instead of a
  command that pipes a download into a shell.
- **Logo download:** the TLS certificate is verified. On a certificate error the logo is skipped with a warning and
  the site reading goes on.
- **Headless browser:** certificate errors are no longer ignored. A page whose certificate is not trusted stops with
  exit code 6; the `site` commands take `--ignore-cert-errors` for your own local site with a self-signed
  certificate, and say on stderr when it is on. A competitor site with an untrusted certificate is listed under
  errors instead of being retried over plain http.
- **No downgrade to http:** a competitor site is no longer read again over plain http after a TLS failure (only
  after a refused, closed, reset, empty or timed-out connection, and stderr names the site), and a logo whose https
  address redirects to plain http is skipped with a warning.
- **Certificate checks and imports:** pinned-key, server-certificate and client-certificate failures count as
  certificate errors too, and `--ignore-cert-errors=VALUE` is refused with exit code 2. The scripts import their
  own modules by plain import statements; the smoke test and the packager refuse TLS-off, pipe-to-shell and
  import-by-name patterns in the shipped scripts.
- **Other agents:** manifests for Codex, Gemini CLI, Antigravity and Cursor, all at the same version as the Claude
  Code plugin, and `agents/openai.yaml` for Codex's skill listing. The README gives the install line for each agent.
- **Language data:** refreshed from gflanguages 0.7.12 (was 0.7.11): two new records, `gvr_Gukh` and `unr_Onao`;
  `gvr` now resolves to `gvr_Gukh`. The font catalog's language index is unchanged (both are under its 1M-speaker
  threshold and carry no exemplars).
- **Screenshots:** the headless browser starts with software GL through ANGLE (`--use-angle=swiftshader`) instead
  of `--disable-gpu`. With that flag Brave 157 repeated the top-left tile across every 2x screenshot, so cards, the
  logo sheet and the review board came out tiled while every gate still passed.
- **GIMP palette export:** palette and colour names are flattened to one line in `palette.gpl`, so a name with a
  line break can no longer end its row early or add a stray colour row.
- **Kit PDF:** the typography page's code sample is set in the brand's mono face, or its text face when the set has
  no mono, instead of a system monospace stack. On Windows that stack embedded Consolas as a Type3 font and failed the
  `pdf-type3-font` gate (#5, reported by @ChoYugyeong). The sample also uses the mono's own weight, so a text weight of
  600 or more no longer makes Chrome synthesise a bold mono (embedded as Type3), and glyphs the mono lacks fall back to
  the text face rather than a system font.
- **Kit PDF:** the kit turns off font synthesis, so bold text on a face loaded without a bold weight (for example
  `<b>` on a 400/500-only text face) is set in the nearest real weight instead of a synthesised bold that the PDF
  embedded as Type3 (#5, diagnosis and fix by @ChoYugyeong).
- **`pdf-type3-font` gate:** the finding names the face behind each Type3 font and says that a synthesised style is
  the usual cause, not only a leaked variable font.

## 1.1.1 (2026-10-11)

Fixes from @andromia3 (#3, #4).

- **Font licences:** a declared licence the skill does not recognise (`unknown`, a misspelling, any other identifier)
  now gates instead of passing as a commercial-font note, and no longer overrides a detected licence. Supported:
  `OFL-1.1`, `Apache-2.0`, `UFL-1.0`, `ITF-FFL-2.0` (with common spellings such as `OFL`, `Apache 2`) and
  `commercial`. A face declared `proprietary` or by vendor name now gates; declare it `commercial`.
- **Token export:** palette and colour names are kept inside their comments in `tokens.css`, `tokens.scss` and
  `tailwind.palette.js`, so a name with `*/` or a line break can no longer end the comment early.
- **Kit:** the `--full` icon and imagery pages are labelled as placeholders.
- **Fixed (docs):** contrast is measured with WCAG 2.2 only. The 1.0.0 notes and README said "WCAG 2 and APCA";
  APCA was never implemented, because its licence restricts independent implementations.

## 1.1.0 (2026-10-10)

Fixes from a first outside contribution (thanks, @brunomolteni, #2).

- **One-colour logos:** parts that end up the same colour are one path, so knocked-out parts no longer show hairline
  seams in PNGs and vector viewers.
- **Extended colours in logos:** `logos` builds the palette with `palette_build.extra`, so a part coloured `ext-n`
  no longer gates as "not a palette role". The saved palette is reused whatever the spelling of the extra's hex
  (`#9EA`, `9ea3a0`, `#9EA3A0`).
- **Kit type page:** every role keeps a weight column, so a mono face is shown, embedded in the PDF and in the embed
  code (`--font-mono`).
- **Kit colour page:** past six full rows, extended colours shrink to name + HEX rows instead of overflowing.

## 1.0.0 (2026-10-05)

First public release.

- **Identity sets from one brief:** logo, typography and colour palette built together from one mechanism, three sets
  by default (up to four), each on one identity card, compared on one board with a comparison table.
- **Measured:** contrast (WCAG 2.2; the original note said "and APCA", corrected above), colour-blindness simulation, glyph coverage for the brand's languages,
  font licences, tabular figures, logo renders at 16 and 32 px. Failed measurements are gates; heuristics are warnings.
- **Logo pipeline:** symbol, wordmark and lockups from one SVG source, with one-colour, reversed, app icon and favicon
  versions. A part that does not read on a ground is drawn in that ground's ink.
- **Brand guidelines kit** for the chosen set: an 8-page PDF (13 with `--full`), logo files, design tokens (CSS, SCSS,
  Tailwind, DTCG JSON) and a font sheet with embed code.
- **Your site:** reads the current logo, type and colours from a URL and previews each set on your own pages.
- **Light setup:** Python 3.10+, a Chromium-based browser and uv. No Node, no manual `pip install`.
- Tested in CI on Linux, macOS and Windows (Python 3.10 and 3.12), plus end-to-end runs in a clean container.
