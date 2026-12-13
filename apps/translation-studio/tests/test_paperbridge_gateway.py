import asyncio
import anyio
import httpx
from fastapi.testclient import TestClient
from studio.paperbridge_gateway import GatewaySettings, create_app

def backend(request):
    if request.url.path=="/auth/me":
        token=request.headers.get("authorization","")
        cookie=request.headers.get("cookie","")
        if token=="Bearer owner-session" or (not token and cookie=="paperbridge_session=owner"):
            return httpx.Response(200,json={"id":2,"username":"admin"})
        if token=="Bearer other-session":return httpx.Response(200,json={"id":3,"username":"other"})
        return httpx.Response(401,json={"detail":"unauthorized"})
    if request.headers.get("authorization")!="Bearer internal-fixture" or "cookie" in request.headers:
        return httpx.Response(401)
    return httpx.Response(200,stream=httpx.ByteStream(b'{"ok":true}'),headers={"Content-Type":"application/json"})

def app(handler=backend,**kw):
    settings=GatewaySettings(token="internal-fixture",owner="admin",max_body_bytes=64)
    return create_app(settings,client_factory=lambda:httpx.AsyncClient(transport=httpx.MockTransport(handler)),**kw)

def test_identity_is_verified_by_existing_site_and_service_key_is_not_user_auth():
    with TestClient(app()) as c:
        for headers,status in [({},401),({"X-Identity":"admin"},401),({"Authorization":"Bearer internal-fixture"},401),({"Authorization":"Bearer other-session"},403)]:
            r=c.get("/api/v1/documents",headers=headers)
            assert r.status_code==status
            assert "private" in r.headers["cache-control"]
        assert c.get("/api/v1/config",headers={"Authorization":"Bearer owner-session","Cookie":"paperbridge_session=other"}).json()=={"ok":True}
        assert c.get("/api/v1/config",headers={"Cookie":"paperbridge_session=owner"}).json()=={"ok":True}

def test_body_limits_auth_failures_and_timeouts():
    with TestClient(app()) as c:
        assert c.post("/api/v1/documents",headers={"Authorization":"Bearer owner-session"},content=b"x"*65).status_code==413
    def failure(request):
        if request.url.path=="/auth/me":raise httpx.ReadTimeout("secret transport detail")
        raise AssertionError("No data request")
    with TestClient(app(failure)) as c:
        r=c.get("/api/v1/config",headers={"Authorization":"Bearer owner-session"})
        assert r.status_code==504 and "secret transport detail" not in r.text
    def broken_key(request):
        return backend(request) if request.url.path=="/auth/me" else httpx.Response(401,text="internal-fixture")
    with TestClient(app(broken_key)) as c:
        r=c.get("/api/v1/config",headers={"Authorization":"Bearer owner-session"})
        assert r.status_code==503 and "internal-fixture" not in r.text

def test_binary_response_is_preserved():
    def binary(request):
        if request.url.path=="/auth/me":return backend(request)
        return httpx.Response(200,stream=httpx.ByteStream(b"PK\x03\x04bytes"),headers={"Content-Type":"application/epub+zip"})
    with TestClient(app(binary)) as c:
        r=c.get("/api/v1/packages/a/download",headers={"Authorization":"Bearer owner-session"})
        assert r.content==b"PK\x03\x04bytes"
        assert r.headers["content-type"]=="application/epub+zip"

def test_disconnect_before_stream_iteration_closes_client():
    clients=[]
    def factory():
        c=httpx.AsyncClient(transport=httpx.MockTransport(backend));clients.append(c);return c
    gateway=create_app(GatewaySettings(token="internal-fixture"),client_factory=factory)
    async def run():
        event=asyncio.Event();sent=False
        async def receive():
            nonlocal sent
            if not sent:sent=True;return {"type":"http.request","body":b"","more_body":False}
            await event.wait();return {"type":"http.disconnect"}
        async def send(message):
            if message["type"]=="http.response.start":event.set();await anyio.sleep(.01)
        scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.3"},"method":"GET","scheme":"http",
               "path":"/api/v1/documents","raw_path":b"/api/v1/documents","root_path":"","query_string":b"",
               "headers":[(b"authorization",b"Bearer owner-session")],"server":("test",80),"client":("test",1),"http_version":"1.1"}
        await gateway(scope,receive,send)
    asyncio.run(run())
    assert len(clients)==1 and clients[0].is_closed


def test_reclaimed_owner_username_cannot_access_original_owner_data():
    def renamed(request):
        if request.url.path=="/auth/me":return httpx.Response(200,json={"id":3,"username":"admin"})
        return backend(request)
    with TestClient(app(renamed)) as c:
        assert c.get("/api/v1/documents",headers={"Authorization":"Bearer other-session"}).status_code==403


def test_home_screen_binding_requires_a_verified_owner_cookie():
    with TestClient(app()) as client:
        endpoint = "/api/v1/config"
        name = "x-studio-offline-scope"
        headers = {"Cookie": "paperbridge_session=owner"}
        response = client.get(endpoint, headers=headers)
        key = response.headers[name]
        assert len(key) == 64 and "owner" not in key and key not in response.text
        assert response.headers["cache-control"] == "private, no-store"
        assert client.get(endpoint, headers=headers).headers[name] == key
        assert name not in client.get("/api/v1/jobs", headers=headers).headers
        assert name not in client.get(endpoint, headers={"Authorization":"Bearer owner-session"}).headers
        assert name not in client.get(endpoint, headers={"Authorization":"Bearer other-session", **headers}).headers
        assert client.get(endpoint, headers={"Authorization":"Bearer "+key}).status_code == 401
        assert name not in client.get(endpoint, headers={"Cookie":"paperbridge_session=invalid"}).headers
