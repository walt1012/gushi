"""Render a short local news edition for browsers and WeChat."""

import json
import random
from datetime import date
from html import escape
from string import Template
from urllib.parse import urlsplit

from gushi.config import INK, LINK, MASTHEAD, MASTHEAD_FONT, MUTED, PROJECT_ROOT, RULE, TEXT_FONT
from gushi.models.notices import Notice
from gushi.services.search.on_this_day import OnThisDayEvent

ASSETS = PROJECT_ROOT / "assets"


def issue_date(day: date) -> str:
    return f"{day.year}年{day.month}月{day.day}日"


def random_cover() -> dict:
    catalog = json.loads((ASSETS / "covers.json").read_text(encoding="utf-8"))
    photos = catalog["rotation"] + catalog.get("weekly_photos", [])
    return random.choice(photos)


def _is_wechat(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower() == "mp.weixin.qq.com"


def _link_text(url: str) -> str:
    if _is_wechat(url):
        return "点击查看原文"
    return escape(url)


def _meta_line(story: Notice) -> str:
    parts = []
    if story.posted_on:
        parts.append(story.posted_on.isoformat())
    if story.source:
        parts.append(story.source)
    return " · ".join(parts)


def render_stories(stories: list[Notice]) -> str:
    if not stories:
        return f'<p style="color:{MUTED}">本期暂无可入稿的消息。</p>'

    sections = []
    for index, story in enumerate(stories, 1):
        meta_line = _meta_line(story)
        meta_detail = (
            f'<span style="margin:0 8px;color:{RULE}">/</span>{escape(meta_line)}'
            if meta_line
            else ""
        )
        meta_html = (
            '<p class="meta" style="margin:0 0 14px;font-size:12px;line-height:1.6;'
            f'letter-spacing:.12em;color:#8b9aa0">'
            f'<span style="color:{LINK};font-weight:600;font-variant-numeric:tabular-nums">'
            f"{index:02d}</span>{meta_detail}</p>"
        )

        heading = (
            f'<h2 style="margin:0 0 14px;color:{INK};font-family:{MASTHEAD_FONT};'
            f'font-size:22px;line-height:1.5;font-weight:700;letter-spacing:.01em">'
            f"{escape(story.title)}</h2>"
        )
        paragraphs = "".join(
            f'<p style="margin:0 0 12px;color:#2d3c42;font-size:16px;line-height:1.9;'
            f'letter-spacing:.01em">{escape(paragraph)}</p>'
            for paragraph in story.public_paragraphs()
        )
        source_url = escape(story.url, quote=True)
        link = (
            f'<a href="{source_url}" style="color:{LINK};font-size:13px;letter-spacing:.08em;'
            "text-decoration:none;border-bottom:1px solid rgba(23,101,109,.38);"
            f'padding-bottom:2px">{_link_text(story.url)}</a>'
        )
        label = (
            ""
            if _is_wechat(story.url)
            else f'<span style="color:{LINK};font-size:13px;letter-spacing:.08em">原文链接：</span><br>'
        )
        source = f'<p class="source" style="margin:18px 0 0;line-height:1.6">{label}{link}</p>'
        spacing = (
            "margin:0"
            if index == 1
            else "margin:38px 0 0;padding:32px 0 0;border-top:1px solid #e3eaec"
        )
        sections.append(
            f'<section class="story" style="{spacing}">{meta_html}{heading}{paragraphs}{source}</section>'
        )

    return "\n".join(sections)


def history_date(day: date, event: OnThisDayEvent) -> str:
    year = f"公元前{-event.year}" if event.year < 0 else str(event.year)
    return f"{year}年{day.month}月{day.day}日"


def render_history(day: date, event: OnThisDayEvent) -> str:
    return (
        f'<section class="history" style="margin:44px 0 0;padding:32px 0 0;border-top:1px solid #e3eaec">'
        f'<h2 style="margin:0 0 10px;color:{INK};font-family:{MASTHEAD_FONT};'
        f'font-size:19px;line-height:1.5;letter-spacing:.02em">历史上的今天</h2>'
        f'<p style="margin:0;color:#2d3c42;font-size:16px;line-height:1.9">'
        f"<strong>{escape(history_date(day, event))}</strong>，{escape(event.description)}</p></section>"
    )


def browser_section(story: Notice, anchor: str, number: int | None = None) -> str:
    meta_line = _meta_line(story)
    number_html = f'<span class="story-number">{number:02d}</span>' if number else ""
    meta_html = (
        f'    <p class="story-meta">{number_html}'
        f'<span class="story-meta-text">{escape(meta_line)}</span></p>'
        if meta_line or number_html
        else ""
    )

    paragraphs = "\n".join(f"    <p>{escape(p)}</p>" for p in story.public_paragraphs())
    source_url = escape(story.url, quote=True)
    label = "" if _is_wechat(story.url) else "<span>原文链接：</span><br>"
    return (
        f'  <article class="story" id="{anchor}" tabindex="-1">\n'
        f"{meta_html}\n"
        f"    <h2>{escape(story.title)}</h2>\n{paragraphs}\n"
        f'    <p class="source">{label}'
        f'<a class="link source-link" href="{source_url}">{_link_text(story.url)}</a></p>\n'
        "  </article>"
    )


def browser_history(day: date, history: OnThisDayEvent) -> str:
    return (
        '  <section class="history" id="history-today" tabindex="-1" aria-labelledby="history-title">\n'
        '    <h2 id="history-title">历史上的今天</h2>\n'
        f"    <p><strong>{escape(history_date(day, history))}</strong>，{escape(history.description)}</p>\n"
        "  </section>"
    )


def preview_html(
    day: date, stories: list[Notice], history: OnThisDayEvent | None, cover: dict
) -> str:
    sections = []
    links = []
    for number, story in enumerate(stories, 1):
        anchor = f"news-{number}"
        links.append((anchor, story.title))
        sections.append(browser_section(story, anchor, number))
    if not sections:
        sections.append("  <p>本期暂无可入稿的消息。</p>")
    if history:
        links.append(("history-today", "历史上的今天"))
        sections.append(browser_history(day, history))

    directory = ""
    if links:
        entries = "\n".join(
            f'        <li><a href="#{anchor}">{escape(label)}</a></li>' for anchor, label in links
        )
        directory = f"""<details class="issue-index" id="issue-index">
    <summary>本期目录</summary>
    <nav aria-label="本期目录">
      <ul>
{entries}
      </ul>
    </nav>
  </details>"""

    day_label = issue_date(day)
    return Template((ASSETS / "edition.html").read_text(encoding="utf-8")).substitute(
        title=f"{MASTHEAD} · {day_label}",
        masthead=MASTHEAD,
        description=f"{day_label}的{MASTHEAD}。每条新闻附有原文链接。",
        date_iso=day.isoformat(),
        date_label=day_label,
        weekday=f"星期{'一二三四五六日'[day.weekday()]}",
        cover_alt=escape(cover["title"], quote=True),
        cover_focus=cover["focus_y"],
        directory=directory,
        stories="\n".join(sections),
    )


def wechat_html(day: date, content: str) -> str:
    edition = issue_date(day)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>{MASTHEAD} · {edition}</title>
<style>
  :root {{ color-scheme:light; background:#fff; color:{INK}; }}
  body {{ margin:0; font-family:{TEXT_FONT}; }}
  .paper {{ max-width:640px; margin:0 auto;
    padding:clamp(38px,6.5vw,68px) clamp(24px,5.5vw,46px) 68px; }}
  .masthead {{ padding-bottom:24px; border-bottom:2px solid {INK}; }}
  .name {{ margin:0; font:700 clamp(34px,7.6vw,44px)/1.2 {MASTHEAD_FONT};
    letter-spacing:-.02em; }}
  .date {{ display:block; margin-top:12px; color:{MUTED}; font-size:13px;
    line-height:1.6; letter-spacing:.1em; font-variant-numeric:tabular-nums; }}
  .issue {{ padding-top:34px; }}
  .issue h2 {{ text-wrap:pretty; }}
  .story {{ overflow-wrap:anywhere; }}
  .story p {{ text-wrap:pretty; }}
  a:focus-visible {{ outline:2px solid {INK}; outline-offset:3px; }}
</style>
</head>
<body>
<main class="paper">
  <header class="masthead"><h1 class="name">{MASTHEAD} · {edition}</h1></header>
  <article class="issue">
    {content}
  </article>
</main>
</body>
</html>
"""


__all__ = [
    "MASTHEAD",
    "MASTHEAD_FONT",
    "TEXT_FONT",
    "ASSETS",
    "INK",
    "MUTED",
    "LINK",
    "RULE",
    "issue_date",
    "random_cover",
    "render_stories",
    "history_date",
    "render_history",
    "browser_section",
    "browser_history",
    "preview_html",
    "wechat_html",
]
