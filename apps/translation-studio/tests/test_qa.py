import pytest


@pytest.mark.parametrize(("source", "translation", "code", "severity"), [
    ("原文", " \t ", "empty_translation", "error"),
    ("原文", "包括かな。", "kana", "warning"),
    ("一緒", "一緒", "identical_source", "warning"),
    ("山", "中国文字" * 10, "length", "warning"),
    ("原文", "抱歉，我无法翻译这段内容。", "refusal", "warning"),
    ("原文", "第一句。\n第二行。", "invalid_structure", "error"),
])
def test_qa_classifies_known_issues(source, translation, code, severity):
    from studio.qa import check_translation

    issues = check_translation(source, translation)
    assert any(f["code"] == code and f["severity"] == severity and f["message"] for f in issues)


def test_qa_clean_translation_has_no_flags():
    from studio.qa import check_translation

    assert check_translation("小さな物語。", "一个小故事。") == []
