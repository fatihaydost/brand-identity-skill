---
type: llm
focus: { source: file, path: brand-identity/pedalka/sets.json }
weight: 1
---

PASS if, in this `sets.json` (the run's last version of `brand-identity/pedalka/sets.json`), every set's `mechanism`, `differs_by` and `logo.concept` are written about the Pedalka brand in the third person: none addresses the reader ("you", "your", "we suggest") and none names or points to another set ("as in A", "unlike set B", "same mark as A").
FAIL if any of these fields addresses the user or the reader, or refers to another set by its letter or name.
