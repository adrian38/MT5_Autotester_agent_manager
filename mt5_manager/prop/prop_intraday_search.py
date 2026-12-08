"""Explora complementos que la estimación diaria de margen no puede resolver."""

from itertools import chain

from .the5ers_hyper_growth_rules import rules_for_capital


def _parents(allocation, optimizer):
    yield allocation
    largest = sorted(allocation, key=lambda key: optimizer.margins[key] * allocation[key], reverse=True)
    for key in largest[:3]:
        if key not in optimizer.required and len(allocation) > 1:
            yield {name: lots for name, lots in allocation.items() if name != key}
        if allocation[key] > 1:
            yield {**allocation, key: allocation[key] // 2}


def _lot_changes(parent, caps, required):
    for key, old in parent.items():
        if key not in required and len(parent) > 1:
            yield {name: lots for name, lots in parent.items() if name != key}
        cap = caps[key]
        for lots in sorted({old - 2, old - 1, old + 1, old + 2, old // 2, old * 2, (cap + old) // 2}):
            if 0 < lots <= cap and lots != old:
                yield {**parent, key: lots}


def _additions(parent, candidates, caps):
    for key in candidates:
        cap = caps[key]
        if cap:
            for lots in sorted({1, max(1, cap // 4), max(1, cap * 54 // 100)}):
                yield {**parent, key: lots}


def _complements(parent, series, caps, days, gain, loss):
    rows = []
    for key, values in series.items():
        if key in parent or not caps[key]:
            continue
        scale = max(1, caps[key] // 2)
        observed = [values[day] * scale for day in days]
        net = sum(observed)
        positive = sum(min(value, gain) for value in observed if value > 0)
        downside = -sum(max(value, -loss) for value in observed if value < 0)
        active = sum(value > gain * 0.08 for value in observed)
        rows.append((key, net, positive - 0.9 * downside, active))
    return tuple(dict.fromkeys(row[0] for index in (1, 2, 3)
                               for row in sorted(rows, key=lambda item: -item[index])[:70]))


def _weak_days(allocation, optimizer, days_by_month):
    counts = optimizer.measure(allocation).monthly_passes
    weakest = sorted(range(len(counts)), key=counts.__getitem__)[:5]
    return tuple(day for index in sorted(weakest) for day in days_by_month[index])


def refine_intraday_composition(optimizer, allocations, strategies, axis, months):
    """Repite la campaña completa antes de aceptar cambios de miembros o de lote."""
    series = {key: item.series for key, item in strategies.items() if item.position_events is not None}
    caps = {key: int(optimizer.capital / margin) for key, margin in optimizer.margins.items()}
    days_by_month = [tuple(i for i, day in enumerate(axis.days) if day.startswith(month)) for month in months]
    rules = rules_for_capital(optimizer.capital)
    gain = rules.target_balance - optimizer.capital
    loss = optimizer.capital - rules.stop_out_level
    best = allocations
    optimizer.stage = "Búsqueda de complementos con margen intradía"
    for _ in range(5):
        previous = best
        for parent in _parents(previous, optimizer):
            weak_days = _weak_days(parent, optimizer, days_by_month)
            candidates = _complements(parent, series, caps, weak_days, gain, loss)
            best = max(chain(
                (best, parent), _lot_changes(parent, caps, optimizer.required),
                _additions(parent, candidates, caps),
            ), key=optimizer.rank)
        if best == previous:
            break
    return best
