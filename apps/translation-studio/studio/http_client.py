"""Bounded, sanitized HTTP operations shared by the three connectors."""

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

import httpx

from .errors import StudioError


# HTTPX logs complete request URLs at INFO. HTTP core DEBUG traces can also
# include headers (e.g. Location). Filter only the current Studio request;
# concurrent, unrelated users of these libraries keep their usual diagnostics.
_private_request = ContextVar("studio_private_http_request", default=False)


def _allow_transport_log(record):
    return not _private_request.get()


for logger_name in (
    "httpx",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
    "hpack.hpack",
    "hpack.table",
):
    logging.getLogger(logger_name).addFilter(_allow_transport_log)


class ConnectorError(StudioError):
    def __init__(self, message, *, status=None, transient=False):
        super().__init__(message)
        self.status = status
        self.transient = transient


@contextmanager
def client_scope(client):
    if client is not None:
        yield client
    else:
        with httpx.Client(follow_redirects=False, timeout=30) as owned:
            yield owned


def trusted_url(value, *, hosts, path=None):
    try:
        parts = urlsplit(value)
        if (
            not isinstance(value, str)
            or not value.isascii()
            or "\\" in value
            or parts.scheme != "https"
            or parts.hostname not in hosts
            or parts.port not in (None, 443)
            or parts.username is not None
            or parts.password is not None
            or parts.fragment
            or path is not None
            and parts.path != path
        ):
            raise ValueError
    except (ValueError, TypeError, UnicodeError):
        raise ConnectorError("服务返回的链接无效。") from None
    return value


def request(client, method, url, *, attempts=3, timeout=30, accepted=(), before_request=None, **kwargs):
    for attempt in range(attempts):
        if before_request is not None:
            before_request()
        token = _private_request.set(True)
        try:
            try:
                response = client.request(method, url, timeout=timeout, follow_redirects=False, **kwargs)
            finally:
                _private_request.reset(token)
        except (httpx.InvalidURL, ValueError, UnicodeError):
            raise ConnectorError("服务地址或认证配置无效。") from None
        except httpx.TransportError:
            error = ConnectorError("远端连接失败或超时。", transient=True)
        else:
            status = response.status_code
            if 200 <= status < 300 or status in accepted:
                return response
            if status in (401, 403):
                raise ConnectorError("authentication_required：请更新服务端登录凭据。", status=status)
            error = ConnectorError(
                f"远端服务返回 HTTP {status}。", status=status, transient=status == 429 or 500 <= status < 600
            )
        if not error.transient or attempt + 1 == attempts:
            raise error
        time.sleep(0.25 * (2**attempt))


def json_object(response):
    try:
        obj = response.json()
    except (ValueError, RecursionError):
        raise ConnectorError("远端服务返回的数据格式无效。") from None
    if not isinstance(obj, dict):
        raise ConnectorError("远端服务返回的数据格式无效。")
    return obj
