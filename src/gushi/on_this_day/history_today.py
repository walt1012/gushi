"""Collect historical events for a calendar date and pick one."""

from dataclasses import dataclass
from random import Random

from gushi.search.qianfan import QUERIES


@dataclass(frozen=True)
class HistoryEvent:
    year: int
    description: str


DEMO_HISTORY = HistoryEvent(
    1906,
    "伦敦地铁皮卡迪利线首段开通，连接哈默史密斯和芬斯伯里公园。",
)


def history_event_for(day, search):
    label = f"{day.month}月{day.day}日"
    candidates = []
    seen_events = set()
    for query in QUERIES["history"]:
        for row in search.query("history", query.format(date=label)):
            if "event" in row:
                year = row.get("year")
                text = " ".join(row["event"].split()) if isinstance(row["event"], str) else ""
                key = (year, text)
                if (
                    isinstance(year, int)
                    and not isinstance(year, bool)
                    and year != 0
                    and year < day.year
                    and text
                    and key not in seen_events
                ):
                    seen_events.add(key)
                    candidates.append((year, text))
    if not candidates:
        return None

    rng = Random(day.isoformat())
    rng.shuffle(candidates)
    year, text = candidates[0]
    return HistoryEvent(year, text)
