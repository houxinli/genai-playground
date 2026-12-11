"""Deterministic segment-level quality flags."""

import re
import unicodedata

_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\uff66-\uff9f]")
_REFUSAL = re.compile(
    r"(?:抱歉|对不起|很抱歉|申し訳|ごめんなさい|sorry).{0,32}"
    r"(?:无法|不能|不便|できません|cannot|can't|unable)"
    r"|^(?:我无法|我不能|i cannot|i can't).{0,16}(?:翻译|提供|translate|assist)",
    re.IGNORECASE,
)
_STRUCTURE = re.compile(r"<\s*/?\s*think\b", re.IGNORECASE)
_LINE_BREAK = re.compile(r"[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")


def check_translation(source: str, text: str) -> list[dict]:
    """Flag a segment for review and label invalid translation structure."""
    if not text.strip():
        return [{"code": "empty_translation", "severity": "error", "message": "译文为空。"}]
    if _LINE_BREAK.search(text) or _STRUCTURE.search(text):
        return [{"code": "invalid_structure", "severity": "error", "message": "译文必须为单段正文。"}]
    translated = unicodedata.normalize("NFC", text.strip())
    original = unicodedata.normalize("NFC", source.strip())
    checks = (
        (_KANA.search(translated), "kana", "译文含日文假名。"),
        (translated == original, "identical_source", "译文与原文相同。"),
        (
            len(translated) > max(20, 3 * len(original))
            or (len(original) >= 20 and 3 * len(translated) < len(original)),
            "length", "译文与原文长度差异较大。",
        ),
        (_REFUSAL.search(translated), "refusal", "译文可能含拒绝模板。"),
    )
    return [{"code": code, "severity": "warning", "message": message} for match, code, message in checks if match]
