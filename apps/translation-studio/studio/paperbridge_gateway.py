"""通过现有站点验证会话的独立代理，不加载交易 API。"""
from __future__ import annotations
import hmac
import os
from dataclasses import dataclass, field
from typing import Callable
import anyio
import httpx
from fastapi import FastAPI, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.responses import StreamingResponse
from .config import Settings

@dataclass(frozen=True)
class GatewaySettings:
    token: str = field(repr=False)
    owner: str = "admin"
    owner_id: int = 2
    auth_url: str = "http://api:8000/auth/me"
    endpoint: str = "http://translation:8765"
    max_body_bytes: int = 20*1024*1024
    cookie_name: str = "paperbridge_session"

    @classmethod
    def from_env(cls):
        config=Settings.from_env()
        config.require_access_token()
        return cls(token=config.access_token, owner=os.environ.get("STUDIO_OWNER_USERNAME","admin"),
                   owner_id=int(os.environ.get("STUDIO_OWNER_USER_ID","2")),
                   cookie_name=os.environ.get("SESSION_COOKIE_NAME", "paperbridge_session"),
                   auth_url=os.environ.get("STUDIO_AUTH_URL","http://api:8000/auth/me"),
                   endpoint=os.environ.get("STUDIO_SERVICE_URL","http://translation:8765"))

class PrivateHeaders:
    def __init__(self, app): self.app=app
    async def __call__(self, scope, receive, send):
        async def private_send(message):
            if message["type"]=="http.response.start":
                headers=[(k,v) for k,v in message.get("headers",[]) if k.lower() not in
                         {b"cache-control",b"vary",b"x-robots-tag",b"x-content-type-options"}]
                message=dict(message,headers=headers+[(b"cache-control",b"private, no-store"),
                    (b"vary",b"Authorization, Cookie"),(b"x-robots-tag",b"noindex, nofollow"),
                    (b"x-content-type-options",b"nosniff")])
            await send(message)
        await self.app(scope,receive,private_send)

def create_app(settings: GatewaySettings|None=None, *, client_factory: Callable|None=None):
    settings=settings or GatewaySettings.from_env()
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
    app.add_middleware(PrivateHeaders)
    factory=client_factory or (lambda:httpx.AsyncClient(timeout=httpx.Timeout(120,connect=5),follow_redirects=False))

    @app.get("/health")
    def health(): return {"status":"ok"}

    @app.api_route("/api/v1/{path:path}",methods=["GET","POST","PUT","PATCH","HEAD"])
    async def proxy(path: str, request: Request):
        auth_headers={k:request.headers[k] for k in ("authorization","cookie") if request.headers.get(k)}
        if not auth_headers:
            raise HTTPException(401,"请先登录 paperbridge。")
        if path.startswith("/") or "\\" in path or any(p in (".","..") for p in path.split("/")) or any(ord(c)<32 for c in path):
            raise HTTPException(400,"工作台路径无效。")
        client=factory()
        upstream=None
        closed=False
        async def cleanup():
            nonlocal closed
            if closed: return
            with anyio.CancelScope(shield=True):
                try:
                    if upstream is not None: await upstream.aclose()
                finally:
                    await client.aclose()
                    closed=True
        try:
            identity=await client.get(settings.auth_url,headers=auth_headers,timeout=10,follow_redirects=False)
            if identity.status_code==401:
                raise HTTPException(401,"登录已失效，请重新登录。")
            if identity.status_code!=200:
                raise HTTPException(502,"暂时无法验证站点登录。")
            try:
                user=identity.json()
                if not isinstance(user,dict) or type(user.get("id")) is not int or user["id"]<=0 or not isinstance(user.get("username"),str):
                    raise ValueError()
            except (ValueError,TypeError):
                raise HTTPException(502,"站点登录响应无效。") from None
            if not settings.owner or user["username"]!=settings.owner or user["id"]!=settings.owner_id:
                raise HTTPException(403,"当前账号没有工作台权限。")
            body=bytearray()
            async for chunk in request.stream():
                if len(body)+len(chunk)>settings.max_body_bytes:
                    raise HTTPException(413,"请求正文超过工作台限制。")
                body.extend(chunk)
            client.cookies.clear()
            headers={"Authorization":"Bearer "+settings.token}
            if request.headers.get("content-type"): headers["Content-Type"]=request.headers["content-type"]
            upstream=await client.send(client.build_request(request.method,
                settings.endpoint.rstrip("/")+"/api/v1/"+path,
                params=request.query_params.multi_items(),content=bytes(body),headers=headers),
                stream=True,follow_redirects=False)
        except httpx.TimeoutException:
            await cleanup()
            raise HTTPException(504,"翻译服务响应超时，请稍后重试。") from None
        except httpx.HTTPError:
            await cleanup()
            raise HTTPException(502,"暂时无法连接翻译服务。") from None
        except BaseException:
            await cleanup()
            raise
        if upstream.status_code in (401,403):
            await cleanup()
            raise HTTPException(503,"翻译服务认证配置尚未就绪。")
        async def content():
            try:
                async for chunk in upstream.aiter_raw(): yield chunk
            finally: await cleanup()
        allowed={"content-type","content-length","content-disposition","content-encoding","etag"}
        response_headers={k:v for k,v in upstream.headers.items() if k.lower() in allowed}
        # iOS copies the login cookie into a Home Screen app but not the browser's local storage.
        if (request.method == "GET" and path == "config" and upstream.status_code == 200
                and "authorization" not in auth_headers and (cookie := request.cookies.get(settings.cookie_name))):
            material = f"studio-device-v1\0{settings.owner_id}\0{cookie}".encode()
            response_headers["X-Studio-Offline-Scope"] = hmac.digest(settings.token.encode(), material, "sha256").hex()
        return StreamingResponse(content(),status_code=upstream.status_code,headers=response_headers,
                                 background=BackgroundTask(cleanup))
    return app
