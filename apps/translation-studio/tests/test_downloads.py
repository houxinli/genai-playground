import httpx
import pytest

from studio.config import Settings
from studio.downloads import ConnectorError, DownloadClient


def client(tmp_path, handler):
    settings = Settings(
        data_dir=tmp_path, pixiv_refresh_token="refresh-private", fanbox_session_id="cookie-private"
    )
    return DownloadClient(
        settings, httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    )


def test_pixiv_paging_auth_ruby_limit(tmp_path):
    paths = []

    def handler(r):
        paths.append(r.url.path)
        if r.url.host == "oauth.secure.pixiv.net":
            assert b"refresh-private" in r.content
            return httpx.Response(200, json={"access_token": "bearer"})
        assert r.headers["Authorization"] == "Bearer bearer"
        if r.url.path == "/v1/user/novels":
            n = 2 if "offset" in r.url.params else 1
            return httpx.Response(
                200,
                json={
                    "novels": [{"id": n, "title": "文", "user": {"id": 7, "name": "作者"}}],
                    "next_url": f"https://app-api.pixiv.net/v1/user/novels?offset={n}",
                },
            )
        return httpx.Response(
            200, text='window.example = { novel: {"text":"[[rb: 山 > やま ]]"}, isOwnWork: false };'
        )

    sources = list(client(tmp_path, handler).fetch("pixiv", "7", 2))
    assert [s["source_id"] for s in sources] == ["1", "2"]
    assert sources[0]["text"] == "山(やま)" and len(paths) == 5


def test_fanbox_paging_rate_limit_article_and_skip(tmp_path):
    calls = []

    def handler(r):
        calls.append(r.url)
        assert r.headers["Cookie"] == "FANBOXSESSID=cookie-private" and "fanbox.cc" in r.headers["Origin"]
        if len(calls) == 1:
            return httpx.Response(429)
        if r.url.path == "/post.listCreator":
            second = "offset" in r.url.params
            return httpx.Response(
                200,
                json={
                    "body": {
                        "items": [{"id": 3}] if second else [{"id": 1}, {"id": 2}],
                        "nextUrl": None if second else "https://api.fanbox.cc/post.listCreator?offset=2",
                    }
                },
            )
        n = r.url.params["postId"]
        kind, body = {
            "1": ("text", {"text": "本文"}),
            "2": ("image", {}),
            "3": (
                "article",
                {
                    "blocks": [
                        {"type": "p", "text": "<ruby>山<rt>やま</rt></ruby>"},
                        {"type": "p", "text": "二"},
                    ]
                },
            ),
        }[n]
        return httpx.Response(
            200, json={"body": {"id": n, "title": "文", "creatorId": "example", "type": kind, "body": body}}
        )

    download = client(tmp_path, handler)
    docs = list(download.fetch("fanbox", "example", 3))
    assert [d["text"] for d in docs] == ["本文", "山(やま)\n二"]
    assert download.failures[0]["source_id"] == "2"


@pytest.mark.parametrize("provider", ["pixiv", "fanbox"])
def test_auth_error_no_secret(tmp_path, provider):
    with pytest.raises(ConnectorError, match="authentication_required") as e:
        list(client(tmp_path, lambda r: httpx.Response(403, text="cookie-private")).fetch(provider, "7", 1))
    assert "cookie-private" not in str(e.value)


def test_forged_next_page(tmp_path):
    def handler(r):
        assert r.url.host == "api.fanbox.cc"
        return httpx.Response(
            200, json={"body": {"items": [], "nextUrl": "https://other.test/post.listCreator"}}
        )

    with pytest.raises(ConnectorError):
        list(client(tmp_path, handler).fetch("fanbox", "example", 3))


@pytest.mark.parametrize("last,expected", [
    ({"type": "codeBlock", "text": "<ruby>literal</ruby>"}, "开头\n<ruby>literal</ruby>"),
    ({"type": "unknown", "text": "private-marker"}, None),
    ({"type": "unknown", "children": [{"label": "private-marker"}]}, None),
])
def test_fanbox_complete_article_or_visible_failure(tmp_path, last, expected):
    def handler(req):
        if req.url.path == "/post.listCreator":
            return httpx.Response(200, json={"body": {"items": [{"id": 1}]}})
        return httpx.Response(200, json={"body": {"id": 1, "creatorId": "example", "type": "article",
            "title": "合成", "body": {"blocks": [{"type": "p", "text": "开头"}, last]}}})

    adapter = client(tmp_path, handler)
    docs = list(adapter.fetch("fanbox", "example", 1))
    assert [doc["text"] for doc in docs] == ([] if expected is None else [expected])
    if expected is None:
        issue, = adapter.failures
        assert issue["source_id"] == "1" and "不支持" in issue["reason"]
        assert "private-marker" not in issue["reason"]
