"""Notice data model and processing."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from gushi.config import CHINA, DATE_ISO_LEN
from gushi.utils import clean, public_url, local_headline
from gushi.utils.exceptions import (
    InvalidParagraphs,
    MissingRequiredFields,
    InvalidUrl,
    InvalidCancelled,
    InvalidLead,
)


@dataclass(frozen=True)
class Notice:
    """A confirmed notice from official sources (inbox.json)."""

    category: str
    title: str
    area: str
    posted_on: date
    source: str
    url: str
    text: str
    paragraphs: tuple[str, ...]
    start: Optional[date | datetime]
    end: Optional[date | datetime]
    cancelled: bool
    lead: bool

    @classmethod
    def from_input(cls, row: dict) -> "Notice":
        category = clean(row.get("category"))
        title = local_headline(row.get("title"))
        fields = {key: clean(row.get(key)) for key in ("area", "source")}
        paragraphs = row.get("paragraphs", [])
        if not isinstance(paragraphs, list) or any(not clean(p) for p in paragraphs):
            raise InvalidParagraphs()
        paragraphs = tuple(clean(p) for p in paragraphs)
        text = clean(row.get("text")) or " ".join(paragraphs)
        if not all((title, fields["source"], text)):
            raise MissingRequiredFields()
        url = public_url(row.get("url", ""))
        if not url:
            raise InvalidUrl()
        posted_on = date.fromisoformat(row["posted_on"])
        start = parse_time(row.get("start"))
        end = parse_time(row.get("end"))
        cancelled = row.get("cancelled", False)
        if not isinstance(cancelled, bool):
            raise InvalidCancelled()
        lead = row.get("lead", False)
        if not isinstance(lead, bool):
            raise InvalidLead()
        if category == "sale" and not cancelled and (start is None or end is None):
            raise ValueError("Sale notices require both a start date and an end date")
        if end and start and boundary(end, inclusive=True) <= boundary(start):
            raise ValueError("The end time must be after the start time")
        return cls(
            category=category,
            title=title,
            posted_on=posted_on,
            url=url,
            text=text,
            paragraphs=paragraphs,
            start=start,
            end=end,
            cancelled=cancelled,
            lead=lead,
            **fields,
        )

    def public_paragraphs(self) -> tuple[str, ...]:
        if self.paragraphs:
            if self.cancelled:
                return ("这项安排已取消。", *self.paragraphs)
            return self.paragraphs
        context = []
        if self.cancelled:
            context.append("这项安排已取消。")
        if self.area and self.area not in self.text:
            context.append(f"通知涉及{self.area}。")
        if not self.cancelled and (self.start or self.end):
            if self.start and self.end:
                context.append(
                    f"时间为{format_local_time(self.start)}至{format_local_time(self.end)}。"
                )
            elif self.start:
                context.append(f"通知所列开始时间为{format_local_time(self.start)}。")
            else:
                context.append(f"通知所列结束时间为{format_local_time(self.end)}。")
        return ("".join(context), self.text) if context else (self.text,)


def parse_time(value: Optional[str]) -> Optional[date | datetime]:
    if not value:
        return None
    if len(value) == DATE_ISO_LEN:
        return date.fromisoformat(value)
    return datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=CHINA)


def boundary(value: date | datetime, inclusive: bool = False) -> datetime:
    if isinstance(value, datetime):
        return value
    day = value + timedelta(days=int(inclusive))
    return datetime.combine(day, time.min, CHINA)


def in_edition(notice: Notice, now: datetime) -> bool:
    day = now.date()
    if notice.posted_on > day:
        return False
    if notice.cancelled or notice.category == "good_news":
        return notice.posted_on in {day, day - timedelta(days=1)}
    if not notice.start and not notice.end and notice.category not in {"water", "power", "sale"}:
        return day - notice.posted_on <= timedelta(days=6)
    if notice.end and boundary(notice.end, inclusive=True) <= now:
        return False
    start_day = boundary(notice.start).date() if notice.start else notice.posted_on
    if not notice.end and start_day < day:
        return False
    return start_day <= day + timedelta(days=2)


def confirmed_notices(rows: list[dict], now: datetime) -> tuple[list[Notice], list[str]]:
    latest = {}
    problems = []
    for index, row in enumerate(rows, 1):
        try:
            item = Notice.from_input(row)
            identity = clean(row.get("id")) or (clean(row.get("title")), item.area, item.start)
            key = (item.category, identity)
            current = latest.get(key)
            if current is None or item.posted_on >= current.posted_on:
                latest[key] = item
        except (KeyError, ValueError, TypeError) as error:
            problems.append(f"Submission {index} needs review ({error})")
    active = [item for item in latest.values() if in_edition(item, now)]
    active.sort(key=lambda item: (item.lead, item.posted_on), reverse=True)
    return active, problems


def submitted_lead(text: str, url: str) -> Optional[dict]:
    if not (text := clean(text)):
        return None
    return {
        "title": "编辑提交的原通知",
        "source": "原文投稿",
        "url": public_url(url),
        "detail": "submitted_notice",
        "text": text[:1600],
        "submitted": True,
    }


def format_local_time(value: date | datetime) -> str:
    day = f"{value.month}月{value.day}日"
    return f"{day} {value:%H:%M}" if isinstance(value, datetime) else day