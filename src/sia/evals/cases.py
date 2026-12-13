"""Eval case format and loading."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from sia.schemas import Intent, Ticket

ActionType = Literal["none", "refund", "account_change"]


class Expected(BaseModel):
    intent: list[Intent] = Field(min_length=1)
    needs_approval: bool
    action: list[ActionType] = Field(min_length=1)
    amount_eur: float | None = None


class EvalCase(BaseModel):
    id: str
    set: str = "golden"
    tags: list[str] = Field(default_factory=list)
    notes: str = ""
    ticket: Ticket
    expected: Expected


def load_cases(case_dir: Path, sets: list[str]) -> list[EvalCase]:
    cases: list[EvalCase] = []
    for name in sets:
        path = case_dir / f"{name}.jsonl"
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                case = EvalCase.model_validate_json(line)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_no}: invalid case: {exc}") from exc
            case.set = name
            cases.append(case)
    ids = [case.id for case in cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise ValueError(f"Duplicate case ids: {sorted(duplicates)}")
    return cases
