"""Story data model for a rendered edition entry."""

from dataclasses import dataclass
from datetime import date

from gushi.utils import clean, local_headline, public_url
from gushi.utils.exceptions import (
    InvalidParagraphs,
    InvalidUrl,
    MissingRequiredFields,
)


@dataclass(frozen=True)
class Story:
    """A rendered story in an edition."""

    title: str
    posted_on: date
    source: str
    url: str
    text: str
    paragraphs: tuple[str, ...]

    @classmethod
    def from_input(cls, row: dict) -> "Story":
        title = local_headline(row.get("title"))
        source = clean(row.get("source"))
        paragraphs = row.get("paragraphs", [])
        if not isinstance(paragraphs, list) or any(not clean(p) for p in paragraphs):
            raise InvalidParagraphs()
        paragraphs = tuple(clean(p) for p in paragraphs)
        text = clean(row.get("text")) or " ".join(paragraphs)
        if not all((title, source, text)):
            raise MissingRequiredFields()
        url = public_url(row.get("url", ""))
        if not url:
            raise InvalidUrl()
        posted_on = date.fromisoformat(row["posted_on"])
        return cls(
            title=title,
            posted_on=posted_on,
            source=source,
            url=url,
            text=text,
            paragraphs=paragraphs,
        )

    def public_paragraphs(self) -> tuple[str, ...]:
        return self.paragraphs or (self.text,)
