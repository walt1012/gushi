"""Render a short local news edition for browsers and WeChat."""

import json
from datetime import date
from html import escape
from pathlib import Path
from string import Template

MASTHEAD = "固始生活"
MASTHEAD_FONT = "'Noto Serif SC','Songti SC','STSong',SimSun,serif"
TEXT_FONT = "'Noto Sans SC','PingFang SC','Microsoft YaHei',sans-serif"
ASSETS = Path(__file__).resolve().parent / "assets"
COVER_FILENAME = "cover.jpg"
INK = "#1e3037"
MUTED = "#52646b"
LINK = "#17656d"
RULE = "#d1dcde"


def issue_date(day):
    return f"{day.year}年{day.month}月{day.day}日"


def cover_for(day, demo=False):
    catalog = json.loads((ASSETS / "covers.json").read_text(encoding="utf-8"))
    if demo:
        return catalog["demo"]
    photos = catalog["rotation"]
    weeks = catalog.get("weeks", {})
    latest = max((week for week in weeks if week <= day.isoformat()), default=None)
    if latest is None:
        return photos[day.toordinal() % len(photos)]

    batch = weeks[latest]
    offset = (day - date.fromisoformat(latest)).days
    if offset < len(batch):
        filename = batch[offset]
        return next(
            photo
            for photo in photos + catalog.get("weekly_photos", [])
            if photo["file"] == filename
        )
    last = next((index for index, photo in enumerate(photos) if photo["file"] == batch[-1]), -1)
    return photos[(last + offset - len(batch) + 1) % len(photos)]


def cover_credit(cover):
    year = f"，{cover['year']}年" if cover.get("year") else ""
    title = escape(cover["title"])
    author = escape(cover["artist"])
    original = escape(cover["source_url"], quote=True)
    license_url = escape(cover["license_url"], quote=True)
    license_name = escape(cover["license"])
    return (
        f'封面照片 <a class="link" href="{original}">{title}</a> · {author}{year} · '
        f'<a class="link" href="{license_url}">{license_name}</a> · 裁切显示'
    )


def render_stories(stories):
    if not stories:
        return f'<p style="color:{MUTED}">本期暂无可入稿的消息。</p>'

    sections = []
    for index, story in enumerate(stories):
        # Format: 2026-12-17 · 微信公众号
        meta_parts = []
        if story.posted_on:
            meta_parts.append(story.posted_on.isoformat())
        if story.source:
            meta_parts.append(story.source)
        meta_line = " · ".join(meta_parts)
        meta_html = (
            f'<p class="meta" style="margin:0 0 8px;color:{MUTED};font-size:13px;line-height:1.5">'
            f"{escape(meta_line)}</p>"
        ) if meta_line else ""

        heading = (
            f'<h2 style="margin:0 0 4px;color:{INK};font-size:23px;line-height:1.45;'
            f'font-weight:700">{escape(story.title)}</h2>'
        )
        paragraphs = "".join(
            f'<p style="margin:0 0 9px;color:{INK};font-size:17px;line-height:1.82">'
            f"{escape(paragraph)}</p>"
            for paragraph in story.public_paragraphs()
        )
        source = (
            '<p class="source" style="margin:0;font-size:14px;line-height:1.6">'
            f'<a href="{escape(story.url, quote=True)}" '
            f'style="display:inline-block;padding:1px 0;color:{LINK};'
            'text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px">'
            f"原文 · {escape(story.source)}</a></p>"
        )
        spacing = (
            "margin:0"
            if index == 0
            else f"margin:30px 0 0;padding:24px 0 0;border-top:1px solid {RULE}"
        )
        sections.append(
            f'<section class="story" style="{spacing}">{heading}{meta_html}{paragraphs}{source}</section>'
        )

    return "\n".join(sections)


def history_date(day, event):
    year = f"公元前{-event.year}" if event.year < 0 else str(event.year)
    return f"{year}年{day.month}月{day.day}日"


def render_history(day, event):
    link_style = f"color:{LINK};text-decoration:underline;text-underline-offset:3px"
    credit = f'<a href="{escape(event.url, quote=True)}" style="{link_style}">资料 · {escape(event.source)}</a>'
    if event.license_url:
        credit += f' · <a href="{escape(event.license_url, quote=True)}" style="{link_style}">CC BY-SA 4.0</a>'

    return (
        f'<section class="history" style="margin:38px 0 0;padding:18px 0 0;border-top:1px solid {RULE}">'
        f'<h2 style="margin:0 0 8px;color:{INK};font-size:18px;line-height:1.5">历史上的今天</h2>'
        f'<p style="margin:0 0 8px;color:{INK};font-size:17px;line-height:1.82">'
        f"<strong>{escape(history_date(day, event))}</strong>，{escape(event.description)}</p>"
        f'<p class="source" style="margin:0;font-size:14px;line-height:1.6">{credit}</p></section>'
    )


def browser_section(story, anchor):
    meta_parts = []
    if story.posted_on:
        meta_parts.append(story.posted_on.isoformat())
    if story.source:
        meta_parts.append(story.source)
    meta_line = " · ".join(meta_parts)
    meta_html = f'    <p class="meta" style="color:{MUTED};font-size:13px;line-height:1.5">{escape(meta_line)}</p>' if meta_line else ""

    paragraphs = "\n".join(f"    <p>{escape(p)}</p>" for p in story.public_paragraphs())
    return (
        f'  <article class="story" id="{anchor}" tabindex="-1">\n'
        f"    <h2>{escape(story.title)}</h2>\n{meta_html}\n{paragraphs}\n"
        f'    <p class="source"><a class="link" href="{escape(story.url, quote=True)}">'
        f"原文 · {escape(story.source)}</a></p>\n"
        "  </article>"
    )


def browser_history(day, history):
    credit = f'<a class="link" href="{escape(history.url, quote=True)}">资料 · {escape(history.source)}</a>'
    if history.license_url:
        license_url = escape(history.license_url, quote=True)
        credit += (
            f' <span class="license">· <a class="link" href="{license_url}">CC BY-SA 4.0</a></span>'
        )
    return (
        '  <section class="history" id="history-today" tabindex="-1" aria-labelledby="history-title">\n'
        '    <h2 id="history-title">历史上的今天</h2>\n'
        f"    <p><strong>{escape(history_date(day, history))}</strong>，{escape(history.description)}</p>\n"
        f'    <p class="source">{credit}</p>\n'
        "  </section>"
    )


def preview_html(day, stories, history, cover):
    sections = []
    links = []
    for number, story in enumerate(stories, 1):
        anchor = f"news-{number}"
        links.append((anchor, story.title))
        sections.append(browser_section(story, anchor))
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
        cover_credit=cover_credit(cover),
        directory=directory,
        stories="\n".join(sections),
    )


def wechat_html(day, content):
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
  .paper {{ max-width:608px; margin:0 auto;
    padding:clamp(34px,6vw,64px) clamp(23px,5vw,42px) 64px; }}
  .masthead {{ padding-bottom:23px; border-bottom:1px solid {RULE}; }}
  .name {{ margin:0; font:700 clamp(35px,8vw,50px)/1.18 {MASTHEAD_FONT};
    letter-spacing:-.035em; }}
  .date {{ display:block; margin-top:11px; color:{MUTED}; font-size:14px;
    line-height:1.55; font-variant-numeric:tabular-nums; }}
  .issue {{ padding-top:29px; }}
  .issue h2 {{ text-wrap:pretty; }}
  .story {{ overflow-wrap:anywhere; }}
  a:focus-visible {{ outline:2px solid {INK}; outline-offset:3px; }}
</style>
</head>
<body>
<main class="paper">
  <header class="masthead"><h1 class="name">{MASTHEAD}</h1>
    <time class="date" datetime="{day.isoformat()}">{edition}</time></header>
  <article class="issue">
    {content}
  </article>
</main>
</body>
</html>
"""
