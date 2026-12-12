"""Page the library without reloading unchanged source and translation pointers."""

import os
import re
from threading import Lock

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


def _matches(document: dict, tokens: list[str]) -> bool:
    fields = ("title", "creator_name", "creator_id", "source_id", "provider", "id")
    text = " ".join(document.get(field, "") for field in fields).casefold()
    return all(token in text for token in tokens)


class Catalog:
    def __init__(self, library: Library):
        self.library = library
        self._root = library.data_dir / "library"
        self._cache: dict[str, tuple[tuple, dict]] = {}
        self._lock = Lock()

    def list_documents(self) -> list[dict]:
        """Refresh changed pointers on every request, including writes by the separate worker."""
        with self._lock:
            if not self._root.is_dir():
                self._cache.clear()
                return []
            cache = {}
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
                    cache[entry.name] = cached
            self._cache = cache
        documents = [summary.copy() for _, summary in cache.values()]
        return sorted(documents, key=lambda doc: (doc["updated_at"], doc["id"]), reverse=True)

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
    ) -> dict:
        """Filter before slicing and keep the author selector independent of the current page."""
        documents = self.list_documents()
        tokens = search.casefold().split()
        names = {}
        matches = []
        for doc in documents:
            author = doc["creator_id"]
            if author not in names or names[author] == author:
                names[author] = doc.get("creator_name") or author
            if (creator and author != creator) or (provider and doc["provider"] != provider):
                continue
            if (status and status != _status(doc)) or (tokens and not _matches(doc, tokens)):
                continue
            progress = reading_for(doc, readings.get(doc["id"]))
            if (favorite and not progress["favorite"]) or (reading and reading != _progress(progress)):
                continue
            matches.append(doc | {"reading": progress})
        if sort == "recent":
            matches.sort(key=lambda doc: doc["reading"]["updated_at"] or "", reverse=True)
        return {
            "items": matches[offset:offset + limit], "offset": offset, "limit": limit,
            "total": len(matches), "total_documents": len(documents),
            "creators": [{"id": key, "name": name} for key, name in sorted(names.items())],
            "continue_reading": self.continue_reading(documents, readings),
        }
