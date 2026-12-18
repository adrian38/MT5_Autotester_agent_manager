"""Exclusiones del uso por el comentario de apertura de la operación real."""
from __future__ import annotations

from typing import Any

from .live_audit_comment_links import comment_key
from .live_audit_core import _trade_view

MAX_COMMENT_LENGTH = 128
MAX_COMMENTS = 1000


def _comment_text(value: Any) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= MAX_COMMENT_LENGTH:
        raise ValueError(f"Escribe un comentario de entre 1 y {MAX_COMMENT_LENGTH} caracteres")
    return value.strip()


def normalize_non_counting_comments(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_COMMENTS:
        raise ValueError(f"El uso admite hasta {MAX_COMMENTS} comentarios que no contabilizan")
    comments = [_comment_text(comment) for comment in value]
    if len({comment_key(comment) for comment in comments}) != len(comments):
        raise ValueError("Ya hay una regla para ese comentario")
    return comments


def change_non_counting_comments(current: Any, change: Any) -> list[str]:
    """Aplica una edición sobre la lista vigente y permite repetir una petición."""
    if not isinstance(change, dict) or set(change) != {"previous", "comment"}:
        raise ValueError("Indica el comentario anterior y el nuevo")
    previous, comment = change["previous"], change["comment"]
    previous = _comment_text(previous) if previous is not None else None
    comment = _comment_text(comment) if comment is not None else None
    comments = normalize_non_counting_comments(current)
    if previous is None:
        return normalize_non_counting_comments(
            comments if comment in comments else [*comments, _comment_text(comment)],
        )
    if previous not in comments:
        if comment is None or comment in comments:
            return comments
        raise ValueError("Ese comentario cambió. Recarga el análisis antes de editarlo")
    index = comments.index(previous)
    if comment is None:
        del comments[index]
    else:
        comments[index] = comment
    return normalize_non_counting_comments(comments)


def split_non_counting_trades(
    trades: list[dict[str, Any]], comments: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not comments:
        return trades, []
    keys = {comment_key(comment) for comment in comments}
    kept, excluded = [], []
    for trade in trades:
        (excluded if comment_key(trade.get("comment")) in keys else kept).append(trade)
    return kept, excluded


def attach_non_counting_trades(detail: dict[str, Any], excluded: list[dict[str, Any]]) -> None:
    if not excluded:
        return
    detail["unmatched_real_operations"].extend({
        "status": "extra", "real": _trade_view(trade),
        "reason": "non_counting_comment",
        "attribution": {
            "strategy": "", "strategy_set": "", "excluded": True,
            "source": "non_counting_comment", "reason": str(trade["comment"]),
        },
    } for trade in excluded)
    summary = detail["real_attribution"]
    summary["excluded"] = summary.get("excluded", 0) + len(excluded)
    summary["excluded_profit"] = round(
        summary.get("excluded_profit", 0) + sum(float(trade["profit"]) for trade in excluded), 2,
    )
