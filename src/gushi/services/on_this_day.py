"""Collect historical events for a calendar date and pick one."""

import html
import re
from dataclasses import dataclass
from datetime import date
from random import Random

import requests

from gushi.infra.config import USER_AGENT

BAIDU_HISTORY_URL = "https://baike.baidu.com/cms/home/eventsOnHistory/{month:02d}.json"
WIKI_HISTORY_URL = (
    "https://api.wikimedia.org/feed/v1/wikipedia/zh/onthisday/events/{month:02d}/{day:02d}"
)
HISTORY_HTTP_TIMEOUT = 20

ON_THIS_DAY_SYSTEM_PROMPT = """你是历史编辑助手。请从用户给出的候选历史事件中随机选择一条。
只输出 JSON：{"events":[{"year": 年份整数, "event": "事件内容"}]}。
必须原样使用候选中的年份和事件文本，不要改写，也不要补充候选之外的事件。"""

_NOTE_PAREN = re.compile(r"[（(]\s*(?:注|备注|说明|来源|核实|仅供参考)[^（）()]*[)）]")
_NOTE_TRAILER = re.compile(r"(?:注|备注|说明)\s*[：:].*$")
_TAG = re.compile(r"<[^>]+>")


def _clean_event(text: str) -> str:
    text = " ".join(text.split())
    text = _NOTE_PAREN.sub("", text)
    text = _NOTE_TRAILER.sub("", text)
    return text.strip(" 。；;，,")


def _clean_html(text: str) -> str:
    return _clean_event(html.unescape(_TAG.sub("", text)))


@dataclass(frozen=True)
class OnThisDayEvent:
    year: int
    description: str


def _valid_year(value, day: date) -> int | None:
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    if year == 0 or year >= day.year:
        return None
    return year


def _baidu_events(day: date) -> list[tuple[int, str]]:
    response = requests.get(
        BAIDU_HISTORY_URL.format(month=day.month),
        headers={"User-Agent": USER_AGENT},
        timeout=HISTORY_HTTP_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        return []
    month_key = f"{day.month:02d}"
    rows = data.get(month_key, {}).get(f"{month_key}{day.day:02d}", [])
    events = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        year = _valid_year(row.get("year"), day)
        title = _clean_html(row.get("title") or "")
        if year is not None and title:
            events.append((year, title))
    return events


def _wiki_events(day: date) -> list[tuple[int, str]]:
    response = requests.get(
        WIKI_HISTORY_URL.format(month=day.month, day=day.day),
        headers={"User-Agent": USER_AGENT},
        timeout=HISTORY_HTTP_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    rows = data.get("events", []) if isinstance(data, dict) else []
    events = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        year = _valid_year(row.get("year"), day)
        text = _clean_html(row.get("text") or "")
        if year is not None and text:
            events.append((year, text))
    return events


def _fetch_history_candidates(day: date) -> list[tuple[int, str]]:
    for fetch in (_baidu_events, _wiki_events):
        try:
            events = fetch(day)
        except (requests.RequestException, ValueError, TypeError, KeyError, OSError):
            continue
        if events:
            return events
    return []


def _select_with_llm(day: date, candidates: list[tuple[int, str]], search):
    label = f"{day.month}月{day.day}日"
    lines = [f"{year}年：{text}" for year, text in candidates]
    query = f"{label} 的候选历史事件：\n" + "\n".join(lines)
    try:
        rows = search.query("history", query, system_prompt=ON_THIS_DAY_SYSTEM_PROMPT)
    except Exception:
        return None
    by_key = {(year, _clean_event(text)): (year, text) for year, text in candidates}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("event"), str):
            continue
        year = _valid_year(row.get("year"), day)
        key = (year, _clean_event(row["event"]))
        if key in by_key:
            chosen_year, chosen_text = by_key[key]
            return OnThisDayEvent(chosen_year, _clean_event(chosen_text))
    return None


def on_this_day_event(day: date, search=None):
    candidates = _fetch_history_candidates(day)
    if not candidates:
        return None
    if search is not None:
        selected = _select_with_llm(day, candidates, search)
        if selected is not None:
            return selected
    rng = Random(day.isoformat())
    rng.shuffle(candidates)
    year, text = candidates[0]
    return OnThisDayEvent(year, _clean_event(text))
