"""Authenticated read-only download adapters with constrained pagination origins."""

import hashlib
import json
import re
from datetime import UTC, datetime
from html import unescape

from .http_client import ConnectorError, client_scope, json_object, request, trusted_url
from .job_inputs import safe_identifier, validate_payload

_PIXIV = "https://app-api.pixiv.net"
_FANBOX = "https://api.fanbox.cc"
# Public Pixiv mobile OAuth client configuration used by PixivPy. User authorization is a separate refresh token.
_PIXIV_CLIENT = "MOBrBDS8blbauoSck0ZfDbtuzpyT"
_PIXIV_SECRET = "lsACyCD94FhDUtGTXi3QzcFE2uU1hqtDaKeqrdwj"
_PIXIV_TIME_SALT = "28c1fdd170a5204386cb1313c7077b34f83e4aaf4aa829ce78c231e05b0bae2c"


def _ruby(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"\[\[rb:\s*([^>\]]+?)\s*>\s*([^\]]+?)\s*\]\]", r"\1(\2)", value)

    def html_ruby(m):
        inner = re.sub(r"<rp\b[^>]*>.*?</rp>", "", m[1], flags=re.IGNORECASE | re.DOTALL)
        inner = re.sub(r"<rt\b[^>]*>(.*?)</rt>", r"(\1)", inner, flags=re.IGNORECASE | re.DOTALL)
        return unescape(re.sub(r"<[^>]+>", "", inner))

    return re.sub(r"<ruby\b[^>]*>(.*?)</ruby>", html_ruby, value, flags=re.IGNORECASE | re.DOTALL)


def _identifier(value):
    value = str(value) if type(value) is int else value
    if not safe_identifier(value):
        raise ConnectorError("来源返回的作品 ID 无效。")
    return value


def _pixiv_headers(client, settings):
    if not settings.pixiv_refresh_token:
        raise ConnectorError("缺少 STUDIO_PIXIV_REFRESH_TOKEN。")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    headers = {
        "User-Agent": "PixivIOSApp/7.13.3 (iOS 14.6; iPhone13,2)",
        "App-OS": "ios",
        "App-OS-Version": "14.6",
    }
    signed = {
        **headers,
        "X-Client-Time": now,
        "X-Client-Hash": hashlib.md5((now + _PIXIV_TIME_SALT).encode()).hexdigest(),
    }
    data = {
        "grant_type": "refresh_token",
        "refresh_token": settings.pixiv_refresh_token,
        "client_id": _PIXIV_CLIENT,
        "client_secret": _PIXIV_SECRET,
        "get_secure_url": "1",
    }
    result = json_object(
        request(client, "POST", "https://oauth.secure.pixiv.net/auth/token", data=data, headers=signed)
    )
    nested = result.get("response")
    token = result.get("access_token") or (nested.get("access_token") if isinstance(nested, dict) else None)
    if not isinstance(token, str) or not token:
        raise ConnectorError("authentication_required：Pixiv 未签发访问令牌。")
    return {**headers, "Authorization": "Bearer " + token}


def _pixiv_detail(client, headers, identity, item, creator):
    reply = request(
        client,
        "GET",
        _PIXIV + "/webview/v2/novel",
        headers=headers,
        params={"id": identity, "viewer_version": "20221031_ai"},
    )
    match = re.search(r"\bnovel\s*:\s*(?=\{)", reply.text)
    if not match:
        raise ConnectorError("Pixiv 未返回可读取的正文。")
    try:
        novel, _ = json.JSONDecoder().raw_decode(reply.text, match.end())
        text = _ruby(novel["text"])
    except (TypeError, KeyError, ValueError, RecursionError):
        raise ConnectorError("Pixiv 正文格式无效。") from None
    author = item.get("user") or {}
    if not isinstance(author, dict) or str(author.get("id", creator)) != creator:
        raise ConnectorError("作品作者与下载任务不一致。")
    return item.get("title"), text, author.get("name")


def _fanbox_detail(client, headers, identity, item, creator):
    detail = json_object(
        request(client, "GET", _FANBOX + "/post.info", headers=headers, params={"postId": identity})
    ).get("body")
    if not isinstance(detail, dict) or detail.get("isRestricted") or not isinstance(detail.get("body"), dict):
        raise ConnectorError("作品受限或无可读取的正文。")
    if str(detail.get("creatorId", creator)) != creator or str(detail.get("id")) != identity:
        raise ConnectorError("作品身份与下载任务不一致。")
    body = detail["body"]
    if detail.get("type") == "text":
        text = _ruby(body.get("text"))
    elif detail.get("type") == "article":
        blocks = body.get("blocks")
        if not isinstance(blocks, list):
            raise ConnectorError("Fanbox 文章段落格式无效。")
        lines = []
        supported = ("p", "text", "header", "heading", "quote", "codeBlock")
        for block in blocks:
            if not isinstance(block, dict) or block.get("type") not in supported:
                raise ConnectorError("Fanbox 文章包含不支持的内容块，已跳过整篇。")
            value = block.get("text")
            if not isinstance(value, str):
                raise ConnectorError("Fanbox 文章段落缺少有效文本，已跳过整篇。")
            lines.append(value if block["type"] == "codeBlock" else _ruby(value))
        text = "\n".join(lines)
    else:
        raise ConnectorError("此 Fanbox 作品类型不支持文本导入。")
    author = detail.get("user")
    return detail.get("title"), text, author.get("name") if isinstance(author, dict) else None


class DownloadClient:
    def __init__(self, settings, client=None, *, cancelled=lambda: False):
        self.settings, self.client, self.cancelled = settings, client, cancelled
        self.failures = []

    def fetch(self, provider, creator_id, limit=20):
        validate_payload("download", {"provider": provider, "creator_id": creator_id, "limit": limit})
        self.failures = []
        with client_scope(self.client) as client:
            if provider == "pixiv":
                headers = _pixiv_headers(client, self.settings)
                host, path = "app-api.pixiv.net", "/v1/user/novels"
                params = {"user_id": creator_id, "filter": "for_ios"}
            else:
                if not self.settings.fanbox_session_id:
                    raise ConnectorError("缺少 STUDIO_FANBOX_SESSION_ID；也可从本地文件导入。")
                headers = {
                    "Origin": "https://www.fanbox.cc",
                    "Referer": "https://www.fanbox.cc/",
                    "Cookie": "FANBOXSESSID=" + self.settings.fanbox_session_id,
                }
                host, path = "api.fanbox.cc", "/post.listCreator"
                params = {"creatorId": creator_id, "limit": min(100, limit)}
            url = "https://" + host + path
            pages, seen = set(), set()
            while url:
                if self.cancelled():
                    raise ConnectorError("下载任务已取消。")
                trusted_url(url, hosts={host}, path=path)
                if url in pages or len(pages) >= 500:
                    raise ConnectorError("来源分页重复或超过上限。")
                pages.add(url)
                reply = json_object(
                    request(client, "GET", url, headers=headers, **({"params": params} if params else {}))
                )
                if provider == "pixiv":
                    items, url = reply.get("novels"), reply.get("next_url")
                    get_detail = _pixiv_detail
                else:
                    page = reply.get("body")
                    if not isinstance(page, dict):
                        raise ConnectorError("Fanbox 未返回作品列表。")
                    items, url = page.get("items"), page.get("nextUrl")
                    get_detail = _fanbox_detail
                if not isinstance(items, list):
                    raise ConnectorError("来源作品列表格式无效。")
                params = None
                for item in items:
                    if not isinstance(item, dict):
                        raise ConnectorError("来源作品资料格式无效。")
                    identity = _identifier(item.get("id"))
                    if identity in seen:
                        continue
                    seen.add(identity)
                    if self.cancelled():
                        raise ConnectorError("下载任务已取消。")
                    try:
                        title, text, author = get_detail(client, headers, identity, item, creator_id)
                        if not text.strip() or not isinstance(title, str) or not title.strip():
                            raise ConnectorError("作品缺少标题或可读取的正文。")
                    except ConnectorError as exc:
                        if exc.status in (401, 403) or exc.transient:
                            raise
                        self.failures.append({"source_id": identity, "reason": str(exc)})
                    else:
                        yield {
                            "provider": provider,
                            "creator_id": creator_id,
                            "source_id": identity,
                            "title": title,
                            "text": text,
                            "metadata": {"author": author} if isinstance(author, str) else {},
                        }
                    if len(seen) >= limit:
                        return
