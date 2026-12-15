"""Choose one past event for the issue's calendar date."""

import re
from dataclasses import dataclass
from random import Random
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup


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


def history_event_for(day):
    title = f"{day.month}月{day.day}日"
    try:
        response = requests.get(
            "https://zh.wikipedia.org/w/api.php",
            params={
                "action": "parse",
                "page": title,
                "prop": "text",
                "variant": "zh-hans",
                "redirects": 1,
                "format": "json",
                "formatversion": 2,
            },
            headers={"User-Agent": "GushiLifeDigest/1.0 (editorial digest; https://openai.com/codex/)"},
            timeout=(4, 8),
        )
        response.raise_for_status()
        text = response.json()["parse"]["text"]
    except (requests.RequestException, KeyError, TypeError, ValueError):
        return None
    if not isinstance(text, str):
        return None

    page = BeautifulSoup(text, "html.parser")
    heading = page.select_one('h2[id="大事记"], h2[id="大事記"]')
    if heading is None:
        return None

    events = set()
    for entry in heading.find_all_next(["h2", "li"]):
        if entry.name == "h2":
            break
        if entry.find_parent("li") or entry.find("li"):
            continue
        for footnote in entry.select("sup.reference, .mw-editsection"):
            footnote.decompose()
        line = " ".join(entry.get_text().split())
        match = re.fullmatch(r"(前?[0-9]{1,4})年\s*[：:]\s*(.{1,160})", line)
        if match:
            year_text, description = match.groups()
            year = int(year_text.replace("前", "-"))
            if year and year < day.year:
                events.add((year, description))

    if not events:
        return None

    year, description = Random(day.isoformat()).choice(sorted(events))
    return HistoryEvent(
        year,
        description,
        "中文维基百科",
        f"https://zh.wikipedia.org/zh-cn/{quote(title)}#{quote(heading['id'])}",
        "https://creativecommons.org/licenses/by-sa/4.0/",
    )
