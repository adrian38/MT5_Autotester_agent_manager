from __future__ import annotations

from pathlib import Path


def _relocated_inside_project(project: Path, normalized: str) -> Path | None:
    """Rebase an absolute path saved before the project folder moved.

    A manual portfolio stores the absolute Windows path of its stable copy
    (`F:\\TRADING\\...\\manual_portfolios\\<uuid>\\sets\\x.set`). When the checkout
    moves to another drive, that path stops existing and only the bare name is
    left for `rglob`, which finds other homonyms with different contents. The
    longest tail of the saved path that exists under the project is the same
    file in its new place; the bare name alone is still left to `rglob`.
    """
    parts = [part for part in normalized.split("/") if part]
    for start in range(len(parts) - 1):
        if parts[start].endswith(":"):
            continue
        candidate = project.joinpath(*parts[start:])
        if candidate.is_file():
            return candidate
    return None


def resolve_portfolio_set(project: Path, raw: str) -> Path:
    """Resolve a saved set path without guessing between different contents."""
    path = Path(raw)
    if path.is_file():
        return path
    normalized = raw.replace("\\", "/")
    for prefix in ("/data/ic/", "/data/axi/", "/data/roboforex/"):
        if normalized.casefold().startswith(prefix):
            candidate = project / normalized[len(prefix):]
            if candidate.is_file():
                return candidate
    relocated = _relocated_inside_project(project, normalized)
    if relocated is not None:
        return relocated
    path = Path(normalized)
    matches = sorted(project.rglob(path.name), key=lambda item: str(item).casefold()) if path.name else []
    if len(matches) == 1:
        return matches[0]
    if matches:
        first_contents = matches[0].read_bytes()
        if all(candidate.read_bytes() == first_contents for candidate in matches[1:]):
            return matches[0]
        raise FileNotFoundError(
            f"Se encontraron varios sets distintos para {path.name or raw}: {len(matches)} coincidencias"
        )
    raise FileNotFoundError(f"No se encontró el set del portafolio: {path.name or raw}")
