"""The only place that knows how to reach a model. Everything else asks for a
LangChain chat model by connection and model name."""

import asyncio
import ipaddress
import re
import socket
import time
from dataclasses import dataclass

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from openai import APIConnectionError, APIResponseValidationError, InternalServerError

from app.crypto import decrypt
from app.models import Connection

# После сбоя отдельного ответа можно перейти к следующей сцене. Ошибки
# доступа, лимита и настроек требуют остановить всю подготовку.
RESPONSE_ERRORS = (
    APIConnectionError,
    APIResponseValidationError,
    InternalServerError,
    httpx.TransportError,
    TimeoutError,
    ConnectionError,
)


@dataclass
class ModelInfo:
    id: str
    name: str
    free: bool | None = None  # None: the endpoint does not publish prices
    image: bool = False  # can produce images
    # What the model produces: text, image, video, other (audio and the like) or unknown
    # when the endpoint does not say. The pickers use it to offer only fitting models.
    kind: str = "unknown"
    # Takes pictures in (owner's notes 30.11, item 129).
    vision: bool = False


# How long one request may wait for its answer. A slow model writing a long answer stays
# well within it; a request the provider has silently dropped ends instead of holding a
# shared slot (app.llm.parallel) and a stopped run forever.
MODEL_TIMEOUT = httpx.Timeout(300, connect=20)


def _public_ip(host: str) -> bool:
    """Разрешает адреса публичной сети."""
    ip = ipaddress.ip_address(host)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def public_url(raw: str) -> bool:
    """Проверяет формат адреса сервиса до сохранения."""
    try:
        url = httpx.URL(raw)
    except httpx.InvalidURL:
        return False
    host = url.host.rstrip(".").lower()
    if url.scheme != "https" or not host or url.userinfo or "%" in host:
        return False
    try:
        return _public_ip(host)
    except ValueError:
        return (
            "." in host
            and not host.endswith((".localhost", ".local", ".internal"))
            and not host.rsplit(".", 1)[1].isnumeric()
        )


def pin_address(request: httpx.Request) -> None:
    """Подключается к проверенному адресу, сохраняя исходное имя для Host и TLS."""
    url = request.url
    if not public_url(str(url)):
        raise httpx.ConnectError("bad_base_url", request=request)
    try:
        addresses = socket.getaddrinfo(url.host, url.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise httpx.ConnectError("bad_base_url", request=request) from exc
    if not addresses or not all(_public_ip(row[4][0]) for row in addresses):
        raise httpx.ConnectError("bad_base_url", request=request)
    request.extensions["sni_hostname"] = url.raw_host.decode("ascii")
    request.url = url.copy_with(host=addresses[0][4][0])


async def _pin_async(request: httpx.Request) -> None:
    """Выполняет проверку DNS вне цикла событий."""
    await asyncio.to_thread(pin_address, request)


def public_get(url: str, **kwargs) -> httpx.Response:
    """Запрашивает данные сервиса без перенаправлений."""
    with httpx.Client(trust_env=False, event_hooks={"request": [pin_address]}) as client:
        return client.get(url, **kwargs)


def chat_model(connection: Connection, model: str, **kwargs) -> BaseChatModel:
    kwargs.setdefault("timeout", MODEL_TIMEOUT)
    if "http_client" not in kwargs:
        kwargs["http_client"] = httpx.Client(
            trust_env=False, event_hooks={"request": [pin_address]}
        )
    kwargs["http_async_client"] = httpx.AsyncClient(
        trust_env=False, event_hooks={"request": [_pin_async]}
    )
    return ChatOpenAI(
        model=model,
        base_url=connection.base_url.rstrip("/"),
        # Local routers accept any key, but the client requires a non-empty one.
        api_key=decrypt(connection.api_key_encrypted) or "none",
        max_retries=3,
        **kwargs,
    )


# Services whose catalogue gives only text models unless asked for every output (owner's
# notes 30.11, item 129: models that only draw or only film come with this filter).
ALL_OUTPUTS = {"output_modalities": "all"}
_SERVICES = ("hubris.pw", "openrouter.ai")
# Models no picker here can use: speech, transcription, embeddings, reranking, moderation.
_HIDDEN = re.compile(r"embed|rerank|whisper|transcri|tts|speech|moderation|guard", re.IGNORECASE)


def service_of(connection: Connection) -> str:
    """ "hubris", "openrouter" or "" for an address of one's own."""
    url = connection.base_url.lower()
    return next((s.split(".")[0] for s in _SERVICES if s in url), "")


def list_models(connection: Connection) -> list[ModelInfo]:
    """Text, drawing and video models of the connection; the rest is hidden."""
    key = decrypt(connection.api_key_encrypted)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    url = f"{connection.base_url.rstrip('/')}/models"
    response = None
    if service_of(connection):
        response = public_get(url, headers=headers, timeout=20, params=ALL_OUTPUTS)
        if response.is_error:
            response = None  # the filter is not known there: as before
    if response is None:
        response = public_get(url, headers=headers, timeout=20)
    response.raise_for_status()
    payload = response.json()
    items = payload.get("data", payload) if isinstance(payload, dict) else payload
    models = [_model_info(item) for item in items if isinstance(item, dict) and item.get("id")]
    usable = [m for m in models if m.kind != "other" and not _HIDDEN.search(m.id)]
    return sorted(usable, key=lambda m: m.id)


def _model_info(item: dict) -> ModelInfo:
    model_id = item["id"]
    pricing = item.get("pricing")
    free: bool | None = True if model_id.endswith(":free") else None
    if isinstance(pricing, dict) and free is None:
        if isinstance(pricing.get("is_free"), bool):
            free = pricing["is_free"]
        else:
            try:
                prices = [float(pricing.get(k) or 0) for k in ("prompt", "completion", "image")]
                free = all(p == 0 for p in prices)
            except (TypeError, ValueError):
                free = None
    architecture = item.get("architecture") or {}
    outputs = item.get("output_modalities") or architecture.get("output_modalities") or []
    if "video" in outputs:
        kind = "video"
    elif "image" in outputs:
        kind = "image"
    elif outputs == ["text"]:
        kind = "text"
    elif outputs:
        kind = "other"
    else:
        kind = "unknown"
    name = item.get("display_name") or item.get("name") or model_id
    inputs = item.get("input_modalities") or architecture.get("input_modalities") or []
    return ModelInfo(
        id=model_id,
        name=name,
        free=free,
        image="image" in outputs,
        kind=kind,
        vision="image" in inputs,
    )


# Prices change rarely; the catalogue is large. One fetch per connection per hour.
PRICES_TTL = 3600
_prices: dict[str, tuple[float, dict[str, tuple[float, float]]]] = {}


def model_prices(connection: Connection) -> dict[str, tuple[float, float]]:
    """Rubles per million input and output tokens, by model, for an endpoint that
    publishes them (Hubris: `pricing.input_rub_per_million`). Empty when it does not or
    cannot be reached: the usage page then shows tokens only."""
    cached = _prices.get(connection.id)
    if cached and time.monotonic() - cached[0] < PRICES_TTL:
        return cached[1]
    found: dict[str, tuple[float, float]] = {}
    try:
        key = decrypt(connection.api_key_encrypted)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        url = f"{connection.base_url.rstrip('/')}/models"
        payload = public_get(url, headers=headers, timeout=20).raise_for_status().json()
        items = payload.get("data", payload) if isinstance(payload, dict) else payload
        for item in items:
            pricing = item.get("pricing") if isinstance(item, dict) else None
            if not isinstance(pricing, dict) or pricing.get("unit", "token") != "token":
                continue
            if "input_rub_per_million" in pricing:
                found[item["id"]] = (
                    float(pricing.get("input_rub_per_million") or 0),
                    float(pricing.get("output_rub_per_million") or 0),
                )
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return cached[1] if cached else {}
    _prices[connection.id] = (time.monotonic(), found)
    return found


BALANCE_NO_LIMIT = "no_limit"  # the key does not see account money and has no limit
BALANCE_UNREACHABLE = "unreachable"


def balance(connection: Connection) -> tuple[float | str | None, str]:
    """What is left on the account and its currency: OpenRouter's `GET /credits` in
    dollars (owner's notes 30.11, item 129), Hubris's `GET /key` in rubles."""
    if service_of(connection) != "openrouter":
        return balance_rub(connection), "RUB"
    key = decrypt(connection.api_key_encrypted)
    if not key:
        return BALANCE_UNREACHABLE, "USD"
    try:
        response = public_get(
            f"{connection.base_url.rstrip('/')}/credits",
            headers={"Authorization": f"Bearer {key}"},
            timeout=10,
        )
        data = response.raise_for_status().json()
        data = data.get("data", data) if isinstance(data, dict) else data
        left = float(data["total_credits"]) - float(data.get("total_usage") or 0)
        return round(left, 4), "USD"
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        return BALANCE_UNREACHABLE, "USD"


def balance_rub(connection: Connection) -> float | str | None:
    """What is left on the account behind the key (Hubris `GET /key`: `balance_kopecks`,
    or the key's own `limit_remaining_kopecks` when it does not see the account money).
    A key that sees neither gives BALANCE_NO_LIMIT; an endpoint that cannot be reached or
    read gives BALANCE_UNREACHABLE."""
    key = decrypt(connection.api_key_encrypted)
    if not key:
        return BALANCE_UNREACHABLE
    try:
        response = public_get(
            f"{connection.base_url.rstrip('/')}/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=10,
        )
        data = response.raise_for_status().json()
        data = data.get("data", data) if isinstance(data, dict) else data
        kopecks = data.get("balance_kopecks", data.get("balanceKopecks"))
        if kopecks is None:
            kopecks = data.get("limit_remaining_kopecks", data.get("limitRemainingKopecks"))
        if kopecks is None:
            view = data.get("money_view", data.get("moneyView"))
            return BALANCE_NO_LIMIT if view == "own" else BALANCE_UNREACHABLE
        return int(kopecks) / 100
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return BALANCE_UNREACHABLE
