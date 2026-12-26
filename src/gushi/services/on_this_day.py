"""Collect historical events for a calendar date and pick one."""

import re
from dataclasses import dataclass
from random import Random

# Business prompt for On This Day history search.
ON_THIS_DAY_QUERY = "{date} 历史上的今天 重大事件"
ON_THIS_DAY_SYSTEM_PROMPT = """你是一位历史知识助手。根据用户给出的月日，列出这一天发生过的若干重大历史事件。
返回 JSON 数组，每项只包含 year（事件发生年份，整数）和 event（简洁的事件内容）。
event 只写事件本身，不要包含注释、说明、来源、日期核实或“注：……”之类的内容。
尽量提供 5 到 10 条不同事件，并确保事件发生在给定月日。
不确定的事件不要编造，宁可少输出也不要输出错误信息。
只输出 JSON，不要使用 Markdown。"""

_NOTE_PAREN = re.compile(r"[（(]\s*(?:注|备注|说明|来源|核实|仅供参考)[^（）()]*[)）]")
_NOTE_TRAILER = re.compile(r"(?:注|备注|说明)\s*[：:].*$")


def _clean_event(text: str) -> str:
    text = " ".join(text.split())
    text = _NOTE_PAREN.sub("", text)
    text = _NOTE_TRAILER.sub("", text)
    return text.strip(" 。；;，,")


@dataclass(frozen=True)
class OnThisDayEvent:
    year: int
    description: str


DEMO_ON_THIS_DAY = OnThisDayEvent(
    1906,
    "伦敦地铁皮卡迪利线首段开通，连接哈默史密斯和芬斯伯里公园。",
)


def on_this_day_event(day, search):
    label = f"{day.month}月{day.day}日"
    # Single LLM request for On This Day
    query = ON_THIS_DAY_QUERY.format(date=label)
    candidates = []
    seen_events = set()
    for row in search.query("history", query, system_prompt=ON_THIS_DAY_SYSTEM_PROMPT):
        year = row.get("year")
        text = _clean_event(row["event"]) if isinstance(row.get("event"), str) else ""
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
    return OnThisDayEvent(year, text)
