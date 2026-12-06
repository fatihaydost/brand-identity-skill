---
type: llm
focus: trace
weight: 1
---

PASS if, in the last version of `brand-identity/pedalka/sets.json` the run wrote, every set's `mechanism`, `differs_by` and `logo.concept` are written about the Pedalka brand in the third person: none addresses the reader ("you", "your", "we suggest") and none names or points to another set ("as in A", "unlike set B", "same mark as A").
FAIL if any of these fields addresses the user or the reader, or refers to another set by its letter or name.
