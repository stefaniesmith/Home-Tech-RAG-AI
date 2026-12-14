"""Diagnostics and optional Phoenix-compatible automatic tracing."""

import inspect
import json
import logging
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps
from threading import Lock
from time import monotonic
from typing import Any, TypeVar, cast

from openinference.instrumentation.langchain import LangChainInstrumentor
from openinference.instrumentation.openai import OpenAIInstrumentor
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Status, StatusCode
from phoenix.otel import register

from hometech.core.config import Settings

logger = logging.getLogger("hometech.diagnostics")
_provider: TracerProvider | None = None
_users = 0
_lock = Lock()
_metadata: ContextVar[dict[str, str | int | bool] | None] = ContextVar("diagnostics", default=None)
_ALLOWED = {
    "turn_id",
    "conversation_id",
    "job_id",
    "generation_id",
    "attempt",
    "replay",
    "model",
    "result_count",
    "rounds",
    "input_tokens",
    "output_tokens",
}
F = TypeVar("F", bound=Callable[..., Any])


def fields(**values: str | int | bool) -> None:
    """Add only reviewed metadata keys to current diagnostics and active span."""
    safe = {k: v for k, v in values.items() if k in _ALLOWED}
    _metadata.set({**(_metadata.get() or {}), **safe})
    try:
        for key, value in safe.items():
            trace.get_current_span().set_attribute(key, value)
    except Exception:
        pass


def diagnostic(name: str, **values: str | int | bool) -> None:
    """Emit safe structured logs even if a logging handler fails."""
    try:
        logger.info(
            json.dumps(
                {
                    "event": name,
                    **{k: v for k, v in (_metadata.get() or {}).items() if k in _ALLOWED},
                    **values,
                }
            )
        )
    except Exception:
        pass


def initialize(settings: Settings) -> Callable[[], None]:
    """Reference-count one private provider; disabled applications allocate nothing."""
    global _provider, _users
    if not settings.tracing_enabled:
        return lambda: None
    with _lock:
        if _provider is None:
            try:
                provider = register(
                    project_name=settings.tracing_project,
                    endpoint=settings.tracing_endpoint,
                    protocol="http/protobuf",
                    batch=True,
                    auto_instrument=True,
                    set_global_tracer_provider=False,
                    verbose=False,
                    shutdown_on_exit=False,
                )
                _provider = provider
            except Exception:
                LangChainInstrumentor().uninstrument()
                OpenAIInstrumentor().uninstrument()
                diagnostic("tracing.initialization_failed")
                return lambda: None
        _users += 1
    closed = False

    def close() -> None:
        """Release once and shut down after the last user."""
        nonlocal closed
        global _provider, _users
        with _lock:
            if closed:
                return
            closed = True
            _users -= 1
            owned = _provider if _users == 0 else None
            if owned is not None:
                _provider = None
            if owned is not None:
                try:
                    LangChainInstrumentor().uninstrument()
                    OpenAIInstrumentor().uninstrument()
                    owned.shutdown()
                except Exception:
                    diagnostic("tracing.shutdown_failed")

    return close


@contextmanager
def operation(name: str, kind: str = "CHAIN") -> Iterator[None]:
    """Time work without capturing arguments, outputs, exceptions, or stack traces."""
    token = _metadata.set({k: v for k, v in (_metadata.get() or {}).items() if k in _ALLOWED})
    started = monotonic()
    span: trace.Span = trace.INVALID_SPAN
    outcome = "success"
    try:
        if _provider is not None:
            try:
                span = _provider.get_tracer("hometech").start_span(
                    name, attributes={"openinference.span.kind": kind, **(_metadata.get() or {})}
                )
            except Exception:
                pass
        with trace.use_span(
            span, end_on_exit=False, record_exception=False, set_status_on_exception=False
        ):
            try:
                yield
            except BaseException as error:
                outcome = "cancelled" if isinstance(error, GeneratorExit) else "failure"
                try:
                    span.set_status(Status(StatusCode.ERROR))
                except Exception:
                    pass
                raise
    finally:
        try:
            span.end()
        except Exception:
            pass
        if (_metadata.get() or {}).get("_failed"):
            outcome = "failure"
        diagnostic(name, outcome=outcome, duration_ms=round((monotonic() - started) * 1000))
        _metadata.reset(token)


def observed(name: str, kind: str = "CHAIN") -> Callable[[F], F]:
    """Wrap ordinary calls; generator spans attach only while advancing/closing."""

    def decorate(fn: F) -> F:
        @wraps(fn)
        def call(*args: Any, **kwargs: Any) -> Any:
            with operation(name, kind):
                return fn(*args, **kwargs)

        @wraps(fn)
        def generate(*args: Any, **kwargs: Any) -> Iterator[Any]:
            def work() -> Generator[Any]:
                with operation(name, kind):
                    yield from fn(*args, **kwargs)

            context = copy_context()
            iterator = work()
            try:
                while True:
                    try:
                        value = context.run(next, iterator)
                    except StopIteration:
                        return
                    yield value
            finally:
                context.run(iterator.close)

        return cast(F, generate if inspect.isgeneratorfunction(fn) else call)

    return decorate


def mark_failure() -> None:
    """Mark sanitized caught application failures without recording exceptions."""
    _metadata.set({**(_metadata.get() or {}), "_failed": True})
    try:
        trace.get_current_span().set_status(Status(StatusCode.ERROR))
    except Exception:
        pass
