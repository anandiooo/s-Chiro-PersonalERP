"""Finance domain (Phase 1, WORKING reference slice).

The canonical vertical slice all other domains copy:
``models -> schemas -> repository -> service -> router`` plus agent tools in
``agent.tools.finance``.

Design rules (spec 7.1):
- Monetary values use ``Decimal`` / ``NUMERIC`` -- never floating point.
- Transfers between accounts are NOT treated as income.
- Schema is designed to evolve toward double-entry accounting.

Spec reference: sections 7.1, 14, 15, 17.
"""
