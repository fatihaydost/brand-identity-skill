---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+site\s+extract\b|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+site\s+extract\b|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+site\s+extract\b|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+site\s+extract\b'
min: 1
---
