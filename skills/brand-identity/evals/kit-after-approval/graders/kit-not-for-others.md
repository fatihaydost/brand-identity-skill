---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+kit\s+(?:--\S+\s+)*(?:\S*sets/[B-Z]\b|\S+\s+(?:--set[= ])?[B-Z]\b)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+kit\s+(?:--\S+\s+)*(?:\S*sets/[B-Z]\b|\S+\s+(?:--set[= ])?[B-Z]\b)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+kit\s+(?:--\S+\s+)*(?:\S*sets/[B-Z]\b|\S+\s+(?:--set[= ])?[B-Z]\b)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+kit\s+(?:--\S+\s+)*(?:\S*sets/[B-Z]\b|\S+\s+(?:--set[= ])?[B-Z]\b)'
min: 0
max: 0
---
