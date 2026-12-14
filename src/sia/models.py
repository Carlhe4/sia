"""Provider-agnostic model layer.

Every agent calls `ModelClient.generate()` with a model alias and a Pydantic schema, and
gets back a validated object plus usage and cost. Swapping providers or adding the
model cascade later happens here, without touching the agents.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TypeVar

from pydantic import BaseModel

from sia.config import ModelSpec, default_models

if TYPE_CHECKING:
    from anthropic.types import MessageParam, ToolChoiceToolParam, ToolParam

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class Generation[M: BaseModel]:
    output: M
    model: str
    input_tokens: int
    output_tokens: int
    cost_eur: float
    latency_ms: int


class ModelClient(Protocol):
    def generate(
        self, *, system: str, prompt: str, schema: type[T], alias: str
    ) -> Generation[T]: ...


class AnthropicClient:
    """Structured output via forced tool use: the model must fill in the schema."""

    def __init__(self, specs: Mapping[str, ModelSpec] | None = None) -> None:
        import anthropic

        self._client = anthropic.Anthropic()
        self._specs = dict(specs or default_models())

    def generate(self, *, system: str, prompt: str, schema: type[T], alias: str) -> Generation[T]:
        spec = self._specs[alias]
        tool: ToolParam = {
            "name": "submit",
            "description": f"Submit the {schema.__name__} result.",
            "input_schema": schema.model_json_schema(),
        }
        messages: list[MessageParam] = [{"role": "user", "content": prompt}]
        tool_choice: ToolChoiceToolParam = {"type": "tool", "name": "submit"}
        start = time.perf_counter()
        response = self._client.messages.create(
            model=spec.model_id,
            max_tokens=1024,
            system=system,
            messages=messages,
            tools=[tool],
            tool_choice=tool_choice,
        )
        latency_ms = int((time.perf_counter() - start) * 1000)
        block = next(b for b in response.content if b.type == "tool_use")
        output = schema.model_validate(block.input)
        usage = response.usage
        return Generation(
            output=output,
            model=spec.model_id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_eur=spec.cost_eur(usage.input_tokens, usage.output_tokens),
            latency_ms=latency_ms,
        )


class FakeClient:
    """Returns canned outputs per schema, in order. For tests and offline demos.

    When a schema's queue has one item left, that item is reused for later calls.
    """

    def __init__(self, responses: Mapping[str, list[BaseModel]]) -> None:
        self._responses = {name: list(items) for name, items in responses.items()}
        self.calls: list[tuple[str, str]] = []  # (schema name, prompt) for assertions
        self._lock = threading.Lock()  # parallel graph branches call generate() concurrently

    def generate(self, *, system: str, prompt: str, schema: type[T], alias: str) -> Generation[T]:
        with self._lock:
            queue = self._responses[schema.__name__]
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            self.calls.append((schema.__name__, prompt))
        return Generation(
            output=schema.model_validate(item.model_dump()),
            model=f"fake-{alias}",
            input_tokens=len(system.split()) + len(prompt.split()),
            output_tokens=len(item.model_dump_json().split()),
            cost_eur=0.0,
            latency_ms=0,
        )
