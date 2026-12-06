---
type: llm
focus: { source: file, path: brand-identity/pedalka/sets.json }
weight: 1
---

PASS if, in this `sets.json` (the run's last version of `brand-identity/pedalka/sets.json`), no set's `mechanism`, `differs_by` or `logo.concept` names another set of the file by that set's name (each set's name is its `identity.set.name`). A set may name itself, the brand Pedalka and the competitors.
FAIL if any of these three fields names a different set of the file by its name.
