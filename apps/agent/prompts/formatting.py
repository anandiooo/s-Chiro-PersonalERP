"""Formatting helpers for deterministic responses (Phase 3).

Chiro must produce a usable answer even with no LLM configured (``llm_provider
=none``), and must never depend on a model to get arithmetic or formatting right.
These helpers turn compact tool results into short Indonesian/English sentences.

Spec reference: sections 9, 27, 34, 35.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


def format_idr(value: str | Decimal | int | float | None) -> str:
    """Format a monetary value as Indonesian rupiah, e.g. ``Rp35.000``.

    Falls back to the raw string when the value is not parseable, so nothing is
    ever silently dropped.
    """
    if value is None:
        return "-"
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)

    negative = amount < 0
    quantized = abs(amount).quantize(Decimal("1"))
    grouped = f"{int(quantized):,}".replace(",", ".")
    return f"{'-' if negative else ''}Rp{grouped}"


def format_quantity(value: int | None, unit: str | None = None) -> str:
    """Format an inventory quantity with its unit, e.g. ``10 pcs``."""
    if value is None:
        return "-"
    return f"{value} {unit}".strip() if unit else str(value)


def _lines_from_dicts(
    items: list[dict[str, Any]],
    *,
    label_key: str,
    detail_keys: tuple[str, ...] = (),
) -> list[str]:
    lines: list[str] = []
    for item in items:
        parts = [str(item.get(label_key, "?"))]
        for key in detail_keys:
            value = item.get(key)
            if value is None:
                continue
            if "amount" in key or "total" in key or "value" in key or "balance" in key:
                value = format_idr(value)
            parts.append(f"{key}={value}")
        lines.append("• " + " | ".join(parts))
    return lines


def summarize_result(tool: str, result: dict[str, Any]) -> str:
    """Render one successful tool result as a compact line or two."""
    if tool == "finance.create_expense":
        category = result.get("category")
        suffix = f" — {category}" if category else ""
        return f"Tercatat: {format_idr(result.get('amount'))}{suffix}."
    if tool == "finance.create_income":
        category = result.get("category")
        suffix = f" — {category}" if category else ""
        return f"Pemasukan tercatat: {format_idr(result.get('amount'))}{suffix}."
    if tool == "finance.create_transfer":
        return f"Transfer tercatat: {format_idr(result.get('amount'))}."
    if tool == "finance.get_balance":
        return f"Saldo: {format_idr(result.get('balance'))}."
    if tool == "finance.get_monthly_summary":
        return (
            f"Bulan {result.get('month')}/{result.get('year')}: "
            f"pengeluaran {format_idr(result.get('total_expense'))}, "
            f"pemasukan {format_idr(result.get('total_income'))}, "
            f"net {format_idr(result.get('net'))}."
        )
    if tool == "finance.get_spending_by_category":
        rows = result.get("by_category") or []
        if not rows:
            return "Belum ada pengeluaran bulan ini."
        return "Pengeluaran per kategori:\n" + "\n".join(
            f"• {row.get('category') or 'lainnya'}: {format_idr(row.get('total'))}"
            for row in rows
        )
    if tool == "finance.list_transactions":
        txns = result.get("transactions") or []
        if not txns:
            return "Belum ada transaksi."
        return "Transaksi terakhir:\n" + "\n".join(
            f"• {t.get('date')} {format_idr(t.get('amount'))} "
            f"{t.get('category') or t.get('description') or ''}".rstrip()
            for t in txns
        )
    if tool == "finance.detect_spending_anomalies":
        rows = result.get("anomalies") or []
        if not rows:
            return "Tidak ada pola pengeluaran yang tidak biasa bulan ini."
        return "Pengeluaran tidak biasa:\n" + "\n".join(
            f"• {row.get('category')}: {format_idr(row.get('current_total'))} "
            f"(biasanya {format_idr(row.get('baseline_average'))})"
            for row in rows
        )

    if tool == "tasks.get_overdue_tasks":
        tasks = result.get("tasks") or []
        if not tasks:
            return "Tidak ada task yang telat."
        return "Task telat:\n" + "\n".join(
            _lines_from_dicts(tasks, label_key="title", detail_keys=("due_date",))
        )
    if tool == "tasks.get_upcoming_tasks":
        tasks = result.get("tasks") or []
        if not tasks:
            return "Tidak ada task dalam beberapa hari ke depan."
        return "Task mendatang:\n" + "\n".join(
            _lines_from_dicts(
                tasks, label_key="title", detail_keys=("due_date", "priority")
            )
        )
    if tool in {"tasks.list_tasks", "projects.list_projects"}:
        key = "tasks" if "tasks" in result else "projects"
        rows = result.get(key) or []
        if not rows:
            return "Belum ada data."
        return "\n".join(
            _lines_from_dicts(
                rows,
                label_key="title" if key == "tasks" else "name",
                detail_keys=("due_date", "priority", "status"),
            )
        )
    if tool == "tasks.create_task":
        due = result.get("due_date")
        return f"Task dibuat: {result.get('title')}" + (f" (due {due})." if due else ".")
    if tool == "tasks.complete_task":
        return f"Task selesai: {result.get('title')}."
    if tool == "tasks.delete_task":
        return f"Task dihapus: {result.get('title')}."

    if tool == "education.get_upcoming_academic_deadlines":
        rows = result.get("deadlines") or []
        if not rows:
            return "Tidak ada deadline akademik dalam rentang itu."
        return "Deadline akademik:\n" + "\n".join(
            f"• {row.get('due_date')} {row.get('course_code')} — {row.get('title')}"
            for row in rows
        )
    if tool == "education.record_grade":
        return (
            f"Nilai tercatat: {result.get('title')} "
            f"{result.get('score')}/{result.get('max_score')}."
        )
    if tool == "education.calculate_grade_projection":
        if result.get("already_achieved"):
            return (
                f"Nilai sekarang {result.get('current_percent')}% — target "
                f"{result.get('target_percent')}% sudah tercapai."
            )
        if not result.get("achievable"):
            return (
                f"Target {result.get('target_percent')}% tidak tercapai: nilai "
                f"sekarang {result.get('current_percent')}%."
            )
        return (
            f"Butuh rata-rata {result.get('required_remaining_percent')}% pada "
            f"sisa komponen ({result.get('remaining_weight_percent')}% bobot) "
            f"untuk mencapai {result.get('target_percent')}%."
        )

    if tool == "inventory.low_stock_items":
        items = result.get("items") or []
        if not items:
            return "Stok aman."
        return "Stok menipis:\n" + "\n".join(
            f"• {i.get('name')}: {format_quantity(i.get('quantity'), i.get('unit'))} "
            f"(min {i.get('min_quantity')})"
            for i in items
        )
    if tool == "inventory.list_inventory":
        items = result.get("items") or []
        if not items:
            return "Inventaris kosong."
        return "\n".join(
            f"• {i.get('name')}: {format_quantity(i.get('quantity'), i.get('unit'))}"
            for i in items
        )

    if tool == "assets.list_assets":
        assets = result.get("assets") or []
        if not assets:
            return "Belum ada aset tercatat."
        return "\n".join(
            f"• {a.get('name')} ({a.get('category')}) — "
            f"{format_idr(a.get('current_value') or a.get('purchase_price'))}"
            for a in assets
        )

    # Generic fallback: never hide that something happened.
    return f"{tool}: ok"


def deterministic_response(
    *,
    tool_results: list[dict[str, Any]],
    clarification: str | None,
    pending_approval: list[dict[str, Any]],
) -> str:
    """Build a response with no LLM involved at all.

    Used when no provider is configured, and as the fallback when a provider
    call fails -- the user still gets a factual answer (spec 34).
    """
    parts: list[str] = []

    for entry in tool_results:
        tool = entry.get("tool", "")
        result = entry.get("result") or {}
        if not entry.get("success"):
            error = entry.get("error") or "gagal"
            parts.append(f"Gagal menjalankan {tool}: {error}")
            continue
        parts.append(summarize_result(tool, result))

    if pending_approval:
        lines = []
        for p in pending_approval:
            line = f"• {p.get('tool')} (butuh {p.get('required')})"
            if p.get("large_write"):
                # Say *why* this one is being held: the user asked for it and the
                # permission was fine, so an unexplained "butuh konfirmasi" reads
                # like a bug rather than a policy (spec 35, Example 5).
                amount = (p.get("arguments") or {}).get("amount")
                line += f" — nominal {amount} di atas batas"
            lines.append(line)
        parts.append(
            "Butuh konfirmasi kamu dulu sebelum aku jalankan:\n" + "\n".join(lines)
        )

    if clarification:
        parts.append(clarification)

    if not parts:
        return "Aku tidak punya data untuk menjawab itu."

    return "\n".join(part for part in parts if part)
