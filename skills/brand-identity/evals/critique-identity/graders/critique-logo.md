---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+critique\b[^;&|]*--logo|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+critique\b[^;&|]*--logo|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+critique\b[^;&|]*--logo|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+critique\b[^;&|]*--logo'
min: 1
---
