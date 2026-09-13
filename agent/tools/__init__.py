"""Tool system (contracts + reference tools).

Every agent action is a controlled ``Tool`` with: name, description, structured
input schema, permission level, validation, error handling, logging, and a
structured result. Tools call domain services -- never repositories or SQL.

``agent.tools.finance`` contains the WORKING reference tools.

Spec reference: sections 12, 36 (RULES 2, 3, 6).
"""
