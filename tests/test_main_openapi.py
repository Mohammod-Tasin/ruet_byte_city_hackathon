"""POST /decide: the Swagger body box (openapi_extra) must not change how the body is parsed."""
import httpx
import pytest
from app.main import app


def _post(content, headers=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.post("/decide", content=content, headers=headers or {})
    import asyncio
    return asyncio.run(go())


def test_openapi_documents_a_json_request_body():
    schema = app.openapi()
    body = schema["paths"]["/decide"]["post"]["requestBody"]
    assert body["required"] is True
    assert body["content"]["application/json"]["schema"] == {"type": "object"}


@pytest.mark.parametrize("raw", [b"not json", b"", b"{", b"[1, 2]", b"[]", b"7", b'"s"', b"null", b"[" * 100000],
                         ids=["text", "empty", "open-brace", "array", "empty-array", "number", "string", "null", "deep-nesting"])
def test_invalid_or_non_object_json_is_400_malformed(raw):
    r = _post(raw)
    assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}


def test_wrong_content_type_is_still_parsed_the_same():
    r = _post(b"[1]", {"content-type": "text/plain"})
    assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}


def test_valid_event_unchanged():
    r = _post(b'{"session_id": "nope", "seq": 1, "type": "LOGIN"}', {"content-type": "application/json"})
    assert r.status_code == 400 and "error" in r.json() and r.json()["error"] != "MALFORMED_JSON"
