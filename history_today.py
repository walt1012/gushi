"""Pick a dated event from historical sources discovered through Qianfan."""

import re
from dataclasses import dataclass
from random import Random

from qianfan import QUERIES, article_body, channel_for, grams


@dataclass(frozen=True)
class HistoryEvent:
    year: int
    description: str
    source: str
    url: str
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
    for query in QUERIES["history"]:
        for row in search.query("history", query.format(date=label)):
            if channel_for(row["host"]) != "douyin" and "weibo." not in row["host"]:
                refs[row["url"]] = row
    candidates = [
        (year, text, ref)
        for ref in refs.values()
        for year, text in historical_facts(ref["text"], day)
    ]
    rng = Random(day.isoformat())
    rng.shuffle(candidates)
    # Prefer accessible publications. A date in a search snippet alone is insufficient.
    checked = {}
    for year, text, ref in sorted(
        candidates, key=lambda item: channel_for(item[2]["host"]) != "web"
    ):
        url = ref["url"]
        if url not in checked and len(checked) < 5:
            checked[url] = list(historical_facts(article_body(url), day))
        for other_year, sentence in checked.get(url, []):
            if other_year == year and len(grams(text, 3) & grams(sentence, 3)) >= 5:
                return HistoryEvent(year, sentence, ref["source"], url)
    # Look for a second publication explicitly recording the same event and date.
    for year, text, ref in candidates[:2]:
        for other in search.query("history", f"{year}年{label} {text[:18]}"):
            if other["host"] == ref["host"] or channel_for(other["host"]) != "web":
                continue
            for y, sentence in historical_facts(other["text"], day):
                if y == year and len(grams(text, 3) & grams(sentence, 3)) >= 5:
                    return HistoryEvent(year, sentence, other["source"], other["url"])
    return None
