"""Convert source timestamps to the existing ICTrading and AXI campaign clock."""

from dataclasses import replace
from datetime import timedelta
from zoneinfo import ZoneInfo


_ROBOFOREX_ZONE = ZoneInfo("Europe/Helsinki")
_NEW_YORK_ZONE = ZoneInfo("America/New_York")
_SERVER_OFFSET_FROM_NEW_YORK = timedelta(hours=7)
PHASE_ONE_CAMPAIGN_CLOCK = "ictrading-axi-server-time"


def _roboforex_stamp(stamp):
    if stamp is None:
        return None
    origin = stamp if stamp.utcoffset() is not None else stamp.replace(tzinfo=_ROBOFOREX_ZONE)
    return origin.astimezone(_NEW_YORK_ZONE).replace(tzinfo=None) + _SERVER_OFFSET_FROM_NEW_YORK


def phase_one_trade_times(trades, broker):
    if broker.strip().upper() != "ROBOFOREX":
        return tuple(trades)
    aligned = []
    for trade in trades:
        opened = _roboforex_stamp(trade.open_time)
        closed = _roboforex_stamp(trade.close_time)
        if opened == trade.open_time and closed == trade.close_time:
            aligned.append(trade)
        else:
            aligned.append(replace(trade, open_time=opened, close_time=closed))
    return tuple(aligned)
