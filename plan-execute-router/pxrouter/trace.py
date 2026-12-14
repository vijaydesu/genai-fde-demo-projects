"""Tracing: one OpenTelemetry span per model call and per approval, plus a JSONL line per event.

Point the tracer provider at an OTLP exporter (Langfuse, Jaeger, Honeycomb) in production; the
tests use the in-memory exporter.
"""
from __future__ import annotations

import json
from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


class Tracer:
    def __init__(self, jsonl: Path | None = None):
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.otel = self.provider.get_tracer("pxrouter")
        self.jsonl = jsonl
        self.events: list[dict] = []
        if jsonl:
            jsonl.parent.mkdir(parents=True, exist_ok=True)
            jsonl.write_text("")

    def event(self, name: str, **attrs) -> None:
        with self.otel.start_as_current_span(name) as span:
            for k, v in attrs.items():
                span.set_attribute(k, v)
        self.events.append({"event": name, **attrs})
        if self.jsonl:
            with self.jsonl.open("a") as f:
                f.write(json.dumps({"event": name, **attrs}) + "\n")

    def spans(self) -> list:
        return list(self.exporter.get_finished_spans())
