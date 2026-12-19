"""Collect historical events for a calendar date and pick one."""

import re
from dataclasses import dataclass
from random import Random

from gushi.search.qianfan import QUERIES, channel_for


@dataclass(frozen=True)
class HistoryEvent:
    year: int
    description: str
    source: str = ""
    url: str = ""
    license_url: str = ""


DEMO_HISTORY = HistoryEvent(
    1906,
    "伦敦地铁皮卡迪利线首段开通，连接哈默史密斯和芬斯伯里公园。",
    "伦敦交通局",
    "https://content.tfl.gov.uk/research-guide-41-a-brief-history-of-the-piccadilly-line.pdf#page=2",
)


def historical_facts(text, day):
    stamp = rf"(?<!\d)([1-9]\d{{2,3}})年\s*0?{day.month}月\s*0?{day.day}日"
    for match in re.finditer(stamp, text):
        year = int(match[1])
        if year >= day.year:
            continue
        tail = text[match.end() :].lstrip(" ，、,:：-")
        sentence = re.match(r"([^。！？…\n]{9,80})[。！]", tail)
        if not sentence:
            continue
        body = sentence[1].strip()
        if (
            re.search(
                r"\d{3,4}年\d{1,2}月\d{1,2}日|[\[\]#@<>]|http|扫码|关注|点击|来源|记者|编辑|广告|转发|农历|星期|(?:今日|今天|昨日|日前)",
                body,
            )
            or len(re.findall(r"[\u4e00-\u9fff]", body)) < 8
        ):
            continue
        yield year, body.replace(",", "，") + "。"


def history_event_for(day, search):
    label = f"{day.month}月{day.day}日"
    refs = {}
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
                    candidates.append((year, text, {"source": "", "url": ""}))
                continue
            host = row.get("host", "")
            if channel_for(host) != "douyin" and "weibo." not in host:
                refs[row["url"]] = row
    candidates.extend(
        (year, text, ref)
        for ref in refs.values()
        for year, text in historical_facts(ref["text"], day)
    )
    if not candidates:
        return None

    rng = Random(day.isoformat())
    rng.shuffle(candidates)
    year, text, ref = candidates[0]
    return HistoryEvent(year, text, ref.get("source", ""), ref.get("url", ""))
