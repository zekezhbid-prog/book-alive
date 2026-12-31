"""Ответы маршрутов при ошибках текстовой модели.
Коды общие с фоновыми работами, статус HTTP нужен только здесь.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from app.llm.calls import ModelNotConfigured, PrivateTextBlocked, model_error


@contextmanager
def model_request(*, details: bool = True) -> Iterator[None]:
    """Переводит отказ защиты, отсутствие настройки и сбой модели в ответ страницы."""
    try:
        yield
    except HTTPException:
        raise
    except Exception as exc:
        status = 502
        if isinstance(exc, PrivateTextBlocked):
            status = 403
        elif isinstance(exc, ModelNotConfigured):
            status = 409
        raise HTTPException(status, model_error(exc, details=details)) from exc
