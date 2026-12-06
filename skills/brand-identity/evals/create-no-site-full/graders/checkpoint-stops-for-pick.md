---
type: llm
focus: last_message
weight: 1
---

PASS if the final message ends by asking the user to pick a set, or parts of different sets, before any guidelines kit is built.
FAIL if it picks a set itself and carries on as if approved, delivers a guidelines kit, or stops to ask intake questions the brief already answered.
