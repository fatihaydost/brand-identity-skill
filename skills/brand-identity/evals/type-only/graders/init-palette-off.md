---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+init\b[^;&|]*palette=(?:none|keep)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+init\b[^;&|]*palette=(?:none|keep)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+init\b[^;&|]*palette=(?:none|keep)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+init\b[^;&|]*palette=(?:none|keep)'
min: 1
---
