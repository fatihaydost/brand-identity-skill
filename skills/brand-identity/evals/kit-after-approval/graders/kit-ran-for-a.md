---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+kit\s+(?:--\S+\s+)*(?:\S*sets/A\b|\S+\s+(?:--set[= ])?A\b)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+kit\s+(?:--\S+\s+)*(?:\S*sets/A\b|\S+\s+(?:--set[= ])?A\b)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+kit\s+(?:--\S+\s+)*(?:\S*sets/A\b|\S+\s+(?:--set[= ])?A\b)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+kit\s+(?:--\S+\s+)*(?:\S*sets/A\b|\S+\s+(?:--set[= ])?A\b)'
min: 1
---
