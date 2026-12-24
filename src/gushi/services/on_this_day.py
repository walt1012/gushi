"""Collect historical events for a calendar date and pick one."""

from dataclasses import dataclass
from random import Random

# Business prompt for On This Day history search.
HISTORY_QUERY = "{date} 历史上的今天 重大事件"
HISTORY_SEARCH_SYSTEM_PROMPT = """你是一位历史知识助手。根据用户给出的月日，列出这一天发生过的若干重大历史事件。
返回 JSON 数组，每项只包含 year（事件发生年份，整数）和 event（简洁的事件内容）。
尽量提供 5 到 10 条不同事件，并确保事件发生在给定月日。
不确定的事件不要编造，宁可少输出也不要输出错误信息。
只输出 JSON，不要使用 Markdown。"""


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
    # Single LLM request for On This Day
    query = HISTORY_QUERY.format(date=label)
    candidates = []
    seen_events = set()
    for row in search.query("history", query, system_prompt=HISTORY_SEARCH_SYSTEM_PROMPT):
        year = row.get("year")
        text = " ".join(row["event"].split()) if isinstance(row.get("event"), str) else ""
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
