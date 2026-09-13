"""Audit log writer (compat shim).

``AuditLog``/``write_audit`` moved to :mod:`core.audit` so every domain can use
them without importing from ``domains.finance``. This module re-exports the
originals so existing imports keep working.

Spec reference: sections 14, 26.
"""

from __future__ import annotations

from core.audit import AuditLog, write_audit

__all__ = ["AuditLog", "write_audit"]
