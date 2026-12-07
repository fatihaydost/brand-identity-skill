---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+init\b[^;&|]*type=(?:keep|none)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+init\b[^;&|]*type=(?:keep|none)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+init\b[^;&|]*type=(?:keep|none)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+init\b[^;&|]*type=(?:keep|none)'
min: 1
---
