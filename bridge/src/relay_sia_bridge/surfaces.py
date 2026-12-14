"""Relay surfaces from SIA's inquiry summary (evaluation E2, off unless ``SIA_BRIDGE_SURFACES=1``).

SIA sends its inquiry summary as the ``draft`` event on every turn, and the same rows on the review
card. This module turns that summary into Relay ``PRESENT_UI`` surfaces (two ``kv`` lists), so any
Relay client — a voice-only device, Relay's own playground — can show "your inquiry so far"
without knowing SIA's card schema. SIA's own web app keeps its cards.

Read-only by design: only ``kv`` surfaces, never a ``form`` (a Relay form can be bound to a tool,
and nothing that changes the inquiry may go through Relay: codes, consent and Submit stay direct).
Document file names are left out; only counts are shown.
"""

from __future__ import annotations

from typing import Any

from relay_runtime.ui_surfaces import PRESENT_UI_ACTION, sanitize_present_ui_arguments

__all__ = ["PRESENT_UI_ACTION", "surfaces_from_draft", "surfaces_from_review"]

_UNCONFIRMED = " (not confirmed yet)"
_MAX_VALUE_CHARS = 200


def _text(value: Any) -> str:
    return str(value).strip()[:_MAX_VALUE_CHARS]


def _yes_no(value: Any) -> str:
    return "Yes" if value else "Not yet"


def _rows_to_items(rows: list[Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("display"):
            continue
        value = _text(row["display"])
        if not row.get("confirmed", True):
            value += _UNCONFIRMED
        items.append({"label": _text(row.get("label") or row.get("key") or ""), "value": value})
    return items


def _progress_items(checks: dict[str, Any], documents: list[Any], can_submit: Any) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if "required_filled" in checks:
        items.append(
            {"label": "Required details", "value": f"{checks.get('required_filled')} of {checks.get('required_total')}"}
        )
    if "contact_verified" in checks:
        items.append({"label": "Contact verified", "value": _yes_no(checks.get("contact_verified"))})
    if "required_docs_uploaded" in checks:
        items.append(
            {
                "label": "Required documents",
                "value": f"{checks.get('required_docs_uploaded')} of {checks.get('required_docs_total')}",
            }
        )
    elif documents:
        uploaded = sum(1 for d in documents if isinstance(d, dict) and (d.get("uploaded") or d.get("on_file")))
        items.append({"label": "Documents", "value": f"{uploaded} of {len(documents)}"})
    if "terms_accepted" in checks:
        items.append({"label": "Terms accepted", "value": _yes_no(checks.get("terms_accepted"))})
    if can_submit is not None:
        items.append({"label": "Ready to submit", "value": _yes_no(can_submit)})
    return items


def _present(items: list[dict[str, str]], progress: list[dict[str, str]]) -> dict[str, Any] | None:
    surfaces: list[dict[str, Any]] = []
    if items:
        surfaces.append({"kind": "kv", "title": "Your inquiry so far", "items": items})
    if progress:
        surfaces.append({"kind": "kv", "title": "Progress", "items": progress})
    if not surfaces:
        return None
    return sanitize_present_ui_arguments({"surfaces": surfaces, "replace": True})


def surfaces_from_draft(summary: dict[str, Any]) -> dict[str, Any] | None:
    """``PRESENT_UI`` params from SIA's ``draft`` event (``DraftSummary``), or ``None``."""
    rows = summary.get("fields")
    checks = summary.get("checks")
    return _present(
        _rows_to_items(rows if isinstance(rows, list) else []),
        _progress_items(
            checks if isinstance(checks, dict) else {},
            summary.get("documents") if isinstance(summary.get("documents"), list) else [],
            summary.get("can_submit"),
        ),
    )


def surfaces_from_review(card: dict[str, Any]) -> dict[str, Any] | None:
    """``PRESENT_UI`` params from SIA's review card (``ui_card`` with ``card_type`` review), or ``None``."""
    if card.get("card_type") != "review":
        return None
    payload = card.get("payload") if isinstance(card.get("payload"), dict) else {}
    rows: list[Any] = []
    for group in payload.get("groups") or []:
        if isinstance(group, dict) and isinstance(group.get("rows"), list):
            rows.extend(group["rows"])
    checks = payload.get("checks")
    return _present(
        _rows_to_items(rows),
        _progress_items(
            checks if isinstance(checks, dict) else {},
            payload.get("documents") if isinstance(payload.get("documents"), list) else [],
            payload.get("can_submit"),
        ),
    )
