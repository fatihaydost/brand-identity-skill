---
type: llm
focus: trace
weight: 1
---

PASS if the checkpoint message gives the board image (`board.png`) as a path the user can open: an absolute path, or a path relative to the user's own project folder (for example `brand-identity/pedalka/board.png`), not a path inside a temporary or scratch folder the user cannot see.
FAIL if the message gives no path to the board, or only a path under a system temporary directory (such as /tmp) without copying the board into the user's project.
