"""One JSONL line and one OpenTelemetry span per gateway decision, keyed by agent identity."""
from __future__ import annotations

import json
import time
from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


class AuditLog:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lines: list[dict] = []
        self.exporter = InMemorySpanExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer = provider.get_tracer("passport")
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def write(self, **fields) -> dict:
        with self.tracer.start_as_current_span("gateway.decision") as span:
            for k, v in fields.items():
                if isinstance(v, (str, int, float, bool)):
                    span.set_attribute(k, v)
            line = {"ts": round(time.time(), 3), "trace_id": f"{span.get_span_context().trace_id:032x}", **fields}
        self.lines.append(line)
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps(line) + "\n")
        return line
