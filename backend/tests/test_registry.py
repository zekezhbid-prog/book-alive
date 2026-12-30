from app.llm.registry import _model_info


def test_hubris_item_uses_its_own_fields():
    info = _model_info(
        {
            "id": "google/gemini-image",
            "display_name": "Google: Gemini Image",
            "output_modalities": ["image", "text"],
            "pricing": {"input_rub_per_million": 63.1, "is_free": False},
        }
    )
    assert info.name == "Google: Gemini Image"
    assert info.free is False
    assert info.image is True
    assert info.kind == "image"


def test_free_flag_from_is_free_and_text_kind():
    info = _model_info(
        {
            "id": "x/y",
            "output_modalities": ["text"],
            "pricing": {"is_free": True},
        }
    )
    assert info.free is True
    assert info.kind == "text"


def test_openrouter_style_pricing_still_works():
    paid = _model_info({"id": "a", "pricing": {"prompt": "0.001", "completion": "0.002"}})
    free = _model_info({"id": "b", "pricing": {"prompt": "0", "completion": "0"}})
    assert paid.free is False and free.free is True


def test_audio_and_video_kinds_and_unknown():
    assert _model_info({"id": "a", "output_modalities": ["text", "audio"]}).kind == "other"
    assert _model_info({"id": "v", "output_modalities": ["video"]}).kind == "video"
    assert _model_info({"id": "u"}).kind == "unknown"


# ---------- owner's notes 30.11, item 129 ----------

import httpx
import pytest

from app.crypto import encrypt
from app.llm import registry
from app.models import Connection

CATALOGUE = [
    {"id": "t/text", "output_modalities": ["text"], "input_modalities": ["text", "image"]},
    {"id": "i/draw", "output_modalities": ["image"]},
    {"id": "v/film", "architecture": {"output_modalities": ["video"]}},
    {"id": "s/speech", "output_modalities": ["audio"]},
    {"id": "e/embed", "output_modalities": ["embeddings"]},
    {"id": "r/rerank-2", "output_modalities": ["text"]},
]


def _connection(url):
    return Connection(name="x", kind="openai", base_url=url, api_key_encrypted=encrypt("k"))


def _serve(monkeypatch, seen, fail_filter=False):
    def get(url, headers=None, timeout=None, params=None):
        seen.append((url, params))
        request = httpx.Request("GET", url)
        if fail_filter and params:
            return httpx.Response(400, request=request)
        if url.endswith("/credits"):
            return httpx.Response(
                200, json={"data": {"total_credits": 10, "total_usage": 2.5}}, request=request
            )
        return httpx.Response(200, json={"data": CATALOGUE}, request=request)

    monkeypatch.setattr(registry, "public_get", get)


def test_services_list_every_output_and_hide_what_cannot_be_used(monkeypatch):
    seen = []
    _serve(monkeypatch, seen)
    models = registry.list_models(_connection("https://openrouter.ai/api/v1"))
    assert seen == [("https://openrouter.ai/api/v1/models", {"output_modalities": "all"})]
    assert {m.id: m.kind for m in models} == {
        "i/draw": "image",
        "t/text": "text",
        "v/film": "video",
    }
    assert next(m for m in models if m.id == "t/text").vision is True
    assert next(m for m in models if m.id == "i/draw").vision is False


def test_a_service_without_the_filter_is_asked_again_and_an_own_address_plainly(monkeypatch):
    seen = []
    _serve(monkeypatch, seen, fail_filter=True)
    assert registry.list_models(_connection("https://api.hubris.pw/v1"))
    assert [p for _, p in seen] == [{"output_modalities": "all"}, None]
    seen.clear()
    _serve(monkeypatch, seen)
    registry.list_models(_connection("http://localhost:4000/v1"))
    assert [p for _, p in seen] == [None]


def test_openrouter_balance_comes_from_credits_in_dollars(monkeypatch):
    seen = []
    _serve(monkeypatch, seen)
    assert registry.balance(_connection("https://openrouter.ai/api/v1")) == (7.5, "USD")
    assert seen[0][0] == "https://openrouter.ai/api/v1/credits"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.test",
        "https://localhost",
        "https://127.0.0.1",
        "https://[::1]",
        "https://[::ffff:127.0.0.1]",
        "https://10.0.0.1",
        "https://user@example.test",
        "https://169.254.1.1",
    ],
)
def test_connection_address(url):
    assert not registry.public_url(url)


def test_destination_and_host(monkeypatch):
    import socket

    addresses = [(0, 0, 0, "", ("1.1.1.1", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: addresses)
    request = httpx.Request("GET", "https://service.test/models")
    registry.pin_address(request)
    assert request.url.host == "1.1.1.1"
    assert request.headers["Host"] == request.extensions["sni_hostname"] == "service.test"
    addresses.append((0, 0, 0, "", ("192.168.1.1", 443)))
    with pytest.raises(httpx.ConnectError):
        registry.pin_address(httpx.Request("GET", "https://service.test/models"))
