"""Page the library without reloading unchanged source and translation pointers."""

import os
import re
import unicodedata
from collections import Counter
from threading import Lock

from .collections import classify, collection_order, entries, with_labels
from .errors import NotFoundError
from .library import Library


def _fingerprint(path: str) -> tuple[int, int, int] | None:
    try:
        stat = os.stat(path, follow_symlinks=False)
    except FileNotFoundError:
        return None
    return stat.st_ino, stat.st_mtime_ns, stat.st_size


def reading_for(document: dict, saved: dict | None) -> dict:
    """Scope progress to a source revision, keeping the work's favorite and concurrency token."""
    saved = saved or {}
    reading = {
        "revision_id": document["revision_id"], "seq": saved.get("seq", 0), "favorite": saved.get("favorite", False),
        "index": None, "fraction": 0.0, "finished": False, "updated_at": None,
    }
    if saved.get("revision_id") == document["revision_id"]:
        reading.update((key, saved[key]) for key in reading if key in saved)
    return reading


def _status(document: dict) -> str:
    if document["stale"]:
        return "stale"
    return "translated" if document["current_version_id"] else "untranslated"


def _progress(reading: dict) -> str:
    if reading["finished"]:
        return "finished"
    return "unread" if reading["index"] is None else "reading"


class Catalog:
    def __init__(self, library: Library):
        self.library = library
        self._root = library.data_dir / "library"
        self._cache: dict[str, tuple[tuple, dict]] = {}
        self._lock = Lock()
        self._index: dict[str, dict] = {}
        self.common_kanji: frozenset[str] = frozenset()

    def list_documents(self) -> list[dict]:
        return self._snapshot()[0]

    def _snapshot(self) -> tuple[list[dict], dict]:
        """Refresh changed pointers on every request, including writes by the separate worker."""
        with self._lock:
            if not self._root.is_dir():
                self._cache.clear()
                self._index = {}
                self.common_kanji = frozenset()
                return [], {}
            cache, index = {}, {}
            with os.scandir(self._root) as entries:
                for entry in entries:
                    if not re.fullmatch(r"[0-9a-f]{64}", entry.name) or not entry.is_dir(follow_symlinks=False):
                        continue
                    source = _fingerprint(entry.path + "/document.json")
                    if source is None:
                        continue
                    identity = (source, _fingerprint(entry.path + "/current.json"))
                    cached = self._cache.get(entry.name)
                    if not cached or cached[0] != identity:
                        try:
                            cached = identity, self.library.get_summary(entry.name)
                        except NotFoundError:
                            continue
                    doc = cached[1]
                    revision = doc["revision_id"]
                    if revision in self._index:
                        index[revision] = self._index[revision]
                    else:
                        try:
                            source_data = self.library.get_revision(doc["id"], revision)
                        except NotFoundError:
                            continue
                        index[revision] = classify(doc, source_data["metadata"])
                        # Count a character at most once per work to avoid overweighting long stories.
                        index[revision]["kanji"] = "".join(sorted(set(re.findall("[一-鿿]", source_data["text"]))))
                    cache[entry.name] = cached
            if index.keys() != self._index.keys():
                counts = Counter(ch for item in index.values() for ch in item["kanji"])
                self.common_kanji = frozenset(ch for ch, _ in sorted(counts.items(), key=lambda pair: (-pair[1],pair[0]))[:600])
            self._index = index
            self._cache = cache
        documents = [summary.copy() for _, summary in cache.values()]
        return sorted(documents, key=lambda doc: (doc["updated_at"], doc["id"]), reverse=True), index

    @staticmethod
    def continue_reading(documents: list[dict], readings: dict) -> list[dict]:
        """Find the last unfinished work independently of the active filters and page."""
        latest = None
        for document in documents:
            saved = readings.get(document["id"])
            if not saved:
                continue
            reading = reading_for(document, saved)
            if _progress(reading) != "reading" or not reading["updated_at"]:
                continue
            if latest is None or reading["updated_at"] > latest["reading"]["updated_at"]:
                latest = document | {"reading": reading}
        return [latest] if latest else []

    def shelf(
        self, readings: dict, *, offset: int = 0, limit: int = 20, search: str = "", creator: str = "",
        provider: str = "", status: str = "", reading: str = "", favorite: bool = False, sort: str = "updated",
        group: str = "", author: str = "", series: str = "", tag: str = "", manifest: bool = False, pixiv: str = "",
    ) -> dict:
        """Count before paging. Each directory keeps the other dimensions' active filters."""
        documents, index = self._snapshot()
        tokens = unicodedata.normalize("NFKC", search).casefold().split()
        selected = {"author": author, "series": series, "tag": tag}
        names, groups, active = {}, {}, {}
        matches = []
        relation = None
        if pixiv:
            from .pixiv_bridge import membership
            relation = set(membership(self.library.data_dir)[pixiv])
        for doc in documents:
            if relation is not None:
                member = doc["creator_id"] if pixiv == "following" else doc["source_id"]
                if doc["provider"] != "pixiv" or member not in relation:
                    continue
            identity = doc["creator_id"]
            info = index[doc["revision_id"]]
            if identity not in names or names[identity] == identity:
                names[identity] = doc.get("creator_name") or identity
            excluded = False
            for dimension, key in selected.items():
                if not key or dimension == group:
                    continue
                if dimension == "tag":
                    found = key in info["tag"] or (key == "none" and not info["tag"])
                    if found:
                        active[dimension] = info["tag"].get(key, "无标签")
                else:
                    found = info[dimension]["key"] == key
                    if found:
                        active[dimension] = info[dimension]["name"]
                if not found:
                    excluded = True
            if excluded or (creator and identity != creator) or (provider and doc["provider"] != provider):
                continue
            if (status and status != _status(doc)) or any(token not in info["search"] for token in tokens):
                continue
            progress = reading_for(doc, readings.get(doc["id"]))
            if (favorite and not progress["favorite"]) or (reading and reading != _progress(progress)):
                continue
            if group:
                for entry in entries(info, group):
                    item = groups.setdefault(entry["key"], entry | {"count": 0, "translated": 0, "finished": 0})
                    item["count"] += 1
                    item["translated"] += _status(doc) == "translated"
                    item["finished"] += bool(progress["finished"])
            else:
                matches.append(doc | {"reading": progress})
        if group:
            return {"groups": sorted(groups.values(), key=lambda row: (
                row["key"] == "none", -row["count"], row["name"].casefold(), row["key"]))}
        if sort in ("recent", "recent_asc"):
            matches.sort(key=lambda doc: (doc["reading"]["updated_at"] or "", doc["id"]), reverse=sort == "recent")
            matches.sort(key=lambda doc: not doc["reading"]["updated_at"])
        elif sort == "updated_asc":
            matches.reverse()
        elif sort in ("series", "series_desc"):
            matches.sort(key=lambda doc: collection_order(doc, index[doc["revision_id"]]), reverse=sort == "series_desc")
        if manifest:
            if creator and not author:
                active["author"] = names.get(creator, creator)
            return {"active": active, "items": [
                {"id": doc["id"], "revision_id": doc["revision_id"], "segment_count": doc["segment_count"],
                 "version_id": None if doc["stale"] else doc["current_version_id"]}
                for doc in matches
            ]}
        return {
            "items": [with_labels(doc, index[doc["revision_id"]]) for doc in matches[offset:offset + limit]],
            "offset": offset, "limit": limit, "active": active,
            "sequence": [doc["id"] for doc in matches] if series and series != "none" and sort in ("series", "series_desc") else [],
            "total": len(matches), "total_documents": len(documents),
            "creators": [{"id": key, "name": name} for key, name in sorted(names.items())],
            "continue_reading": self.continue_reading(documents, readings),
        }
