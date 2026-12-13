"""Compact, revision-scoped discovery data for the private reading shelf."""

import re
import unicodedata
from datetime import UTC, datetime

from .storage import digest_json


def _text(value: object) -> str:
    return unicodedata.normalize("NFKC", value).strip() if isinstance(value, str) else ""


def _key(*values: str) -> str:
    return digest_json(values)[:24]


def _date(metadata: dict) -> float:
    for field in ("published_at", "source_published_at", "create_date"):
        try:
            date = datetime.fromisoformat(_text(metadata.get(field)))
            return (date if date.tzinfo else date.replace(tzinfo=UTC)).timestamp()
        except (ValueError, OverflowError, OSError):
            continue
    return float("inf")


def classify(doc: dict, metadata: dict) -> dict:
    """The legacy corpus uses comma-separated tags and often lacks a series ordinal."""
    author = doc["creator_id"]
    provider = doc["provider"]
    name = doc.get("creator_name") or author
    series = metadata.get("series")
    series = series if isinstance(series, dict) else {}
    title = _text(series.get("title")) or _text(metadata.get("series_title"))
    order = str(series.get("order", "")).strip()
    number = int(order) if title and re.fullmatch("[0-9]{1,8}", order) else None
    labels = metadata.get("tags")
    if isinstance(labels, str):
        labels = re.split("[,，]", labels)
    tags = {}
    for tag in labels if isinstance(labels, list) else []:
        label = _text(tag.get("name") if isinstance(tag, dict) else tag).lstrip("#").strip()
        if label:
            tags.setdefault(_key("tag", label.casefold()), label)
    fields = [doc["title"], name, author, provider, doc["source_id"], doc["id"],
              metadata.get("title_zh"), title, *tags.values()]
    return {
        "author": {"key": _key(provider, author), "name": name, "provider": provider},
        "series": {"key": _key(provider, author, title.casefold()) if title else "none",
                   "name": title or "独立作品", "creator": name if title else ""},
        "tag": tags,
        "number": number,
        "published": _date(metadata),
        "search": " ".join(_text(value) for value in fields).casefold(),
    }


def entries(info: dict, group: str) -> list[dict]:
    if group == "tag":
        return [{"key": key, "name": name} for key, name in info["tag"].items()] or [
            {"key": "none", "name": "无标签"}]
    return [info[group]]


def collection_order(doc: dict, info: dict) -> tuple:
    return (info["number"] is None, info["number"] or 0, info["published"],
            doc["source_id"].zfill(24), doc["id"])


def with_labels(doc: dict, info: dict) -> dict:
    return doc | {
        "author": info["author"],
        "series": info["series"] if info["series"]["key"] != "none" else None,
        "series_order": info["number"],
        "tags": entries(info, "tag") if info["tag"] else [],
    }
