---
type: tool_used
tool: Bash
input_match: 'brand\.py\W{0,3}\s+mix\b(?=[^;&|]*A:logo)(?=[^;&|]*B:palette)|(\w+)\s*\(\)\s*\{[^}]*brand\.py[^}]*\}[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\1\s+mix\b(?=[^;&|]*A:logo)(?=[^;&|]*B:palette)|(?:\\n|\b)alias\s+(\w+)=[^;&|]*brand\.py[\s\S]*?(?:[;&|(\n]|\\n|\bdo|\bthen)\s*\2\s+mix\b(?=[^;&|]*A:logo)(?=[^;&|]*B:palette)|(\w+)=(?:\\?\")?[^\"\;&|]*brand\.py[\s\S]*?\$\{?\3\}?\s+mix\b(?=[^;&|]*A:logo)(?=[^;&|]*B:palette)'
min: 1
---
