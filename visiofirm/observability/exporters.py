"""Sentry and OpenTelemetry: optional, off by default, configured only by the environment.

* ``VISIOFIRM_SENTRY_DSN`` with ``pip install 'visiofirm[sentry]'`` sends what
  VisioFirm logs at ERROR -- every incident is -- to Sentry, through the same
  redaction as incidents. No personal data: ``send_default_pii`` stays off.
* ``OTEL_EXPORTER_OTLP_ENDPOINT`` with ``pip install 'visiofirm[otel]'`` traces
  requests, SQL and outgoing HTTP to an OTLP collector, and each incident event
  records its trace id.

Neither sends anything until it is configured. A variable set without its
extra installed logs a warning and changes nothing.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from pydantic import JsonValue

import visiofirm
from visiofirm.observability.redact import map_strings, redact
from visiofirm.schemas_incidents import Exporters

if TYPE_CHECKING:  # pragma: no cover - import-time typing only
    from fastapi import FastAPI

    from visiofirm.config import Settings

logger = logging.getLogger(__name__)

# Keys whose values never leave, whatever they hold.
_SECRET_KEYS = {"authorization", "cookie", "cookies", "set-cookie", "x-api-key", "password", "token", "email"}


# Which exporters this process turned on.
STATE = Exporters(sentry=False, opentelemetry=False)


def scrub(value: JsonValue) -> JsonValue:
    """``value`` with every string redacted and every secret-named key emptied."""
    if isinstance(value, dict):
        return {k: "<redacted>" if k.lower() in _SECRET_KEYS else scrub(v) for k, v in value.items()}
    return map_strings(value, redact) if not isinstance(value, list) else [scrub(v) for v in value]


def _before_send(event: dict[str, JsonValue], hint: object) -> dict[str, JsonValue]:
    event.pop("user", None)
    scrubbed = scrub(event)
    return scrubbed if isinstance(scrubbed, dict) else event


def install(app: FastAPI, settings: Settings) -> None:
    """Turn on what the environment asks for. Called once, before the app serves."""
    if settings.sentry_dsn is not None and not STATE.sentry:
        _sentry(settings.sentry_dsn.get_secret_value())
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") and not STATE.opentelemetry:
        _opentelemetry(app)


def _sentry(dsn: str) -> None:
    try:
        import sentry_sdk
    except ImportError:
        logger.warning(
            "VISIOFIRM_SENTRY_DSN is set but Sentry is not installed: pip install 'visiofirm[sentry]'"
        )
        return
    sentry_sdk.init(
        dsn=dsn,
        release=f"visiofirm@{visiofirm.__version__}",
        send_default_pii=False,
        # Only the logging integration and its defaults: every incident is
        # logged at ERROR once, so nothing reaches Sentry twice.
        auto_enabling_integrations=False,
        before_send=_before_send,
    )
    STATE.sentry = True
    logger.info("Errors are also sent to Sentry")


def _opentelemetry(app: FastAPI) -> None:
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.warning(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set but OpenTelemetry is not installed: pip install 'visiofirm[otel]'"
        )
        return
    from visiofirm.db.engine import get_engine

    resource = Resource.create({"service.name": "visiofirm", "service.version": visiofirm.__version__})
    provider = TracerProvider(resource=resource)
    # The exporter reads its endpoint, headers and protocol from the OTEL_* variables.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
    SQLAlchemyInstrumentor().instrument(engine=get_engine())
    HTTPXClientInstrumentor().instrument()
    STATE.opentelemetry = True
    logger.info("Traces go to %s", os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"])


def current_trace_id() -> str | None:
    """The trace this code runs in, as 32 hex digits, when tracing is on."""
    if not STATE.opentelemetry:
        return None
    from opentelemetry import trace

    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None
