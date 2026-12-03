from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


class ProviderError(RuntimeError):
    def __init__(self, code: str, message: str, *, trace: dict | None = None, repairable: bool = False):
        super().__init__(message)
        self.code = code
        self.trace = trace or {}
        self.repairable = repairable


@dataclass
class Inference:
    data: dict
    trace: dict
    references: list[dict]


class LLMProvider(Protocol):
    def status(self) -> dict: ...

    def quota(self) -> dict: ...

    def infer(self, *, model: str | None = None, role: str, instructions: str, context: dict,
              schema: type[BaseModel], project_id: str, tools: dict[str, tuple[str, ...]]) -> Inference: ...
