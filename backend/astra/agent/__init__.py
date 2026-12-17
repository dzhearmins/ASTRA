"""Synchronous, checkpointed research for the OFFLINE worker only."""

import json
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
from time import monotonic
from typing import Any

from astra.oracle.financials import utc

from . import model, tools

type Object = dict[str, Any]
_SCOPE = "research.read"
_MAX_TURNS = 8


def _digest(data: Object) -> str:
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _restore(
    checkpoint: Object | None, binding: str, as_of: str, snapshot: tools.Snapshot
) -> Object:
    if checkpoint is None:
        return {
            "binding": binding,
            "stage": "ready",
            "assignment": asdict(model.RESEARCH),
            "cursor": 0,
            "calls": [],
            "pages": [],
            "records": [],
        }
    # Checksum detects accidental corruption in trusted worker storage. This is
    # not a signature, and callers may never supply a checkpoint via the model.
    state = deepcopy(checkpoint)
    checksum = state.pop("checksum", None)
    if checksum != _digest(state) or state.get("binding") != binding:
        raise ValueError("invalid_checkpoint")
    if state["stage"] == "blocked":
        raise ValueError(state["error"])
    if state["stage"] not in {"ready", "tool_requested", "tool_result", "completed"}:
        raise ValueError("invalid_checkpoint")
    rows = snapshot(as_of)
    if state["records"] != rows[: len(state["records"])]:
        raise ValueError("stale_checkpoint")
    return state


def _check(guard: Callable[[], bool]) -> None:
    if not guard():
        raise InterruptedError("research_interrupted")


def run(
    task_id: str,
    question: str,
    as_of: str,
    checkpoint: Object | None,
    save: Callable[[Object], bool],
    guard: Callable[[], bool],
    *,
    snapshot: tools.Snapshot,
    assignment: model.Assignment | None = None,
    prior: list[Object] | None = None,
) -> Object:
    """Persist every transition; only lease-checked callbacks touch storage."""
    _check(guard)
    as_of = utc(as_of)
    binding = _digest({"task": task_id, "question": question, "as_of": as_of, "version": 1})
    state = _restore(checkpoint, binding, as_of, snapshot)
    if assignment is not None:
        if checkpoint is not None and state["assignment"] != asdict(assignment):
            raise ValueError("assignment_mismatch")
        state["assignment"] = asdict(assignment)
    config = model.Assignment(**state["assignment"])
    calls: list[Object] = state["calls"]
    pages: list[Object] = state["pages"]
    records: list[dict[str, str]] = state["records"]

    def persist(stage: str) -> None:
        _check(guard)
        state["stage"] = stage
        state["cost"] = model.cost(config, calls)
        if not save(deepcopy({**state, "checksum": _digest(state)})):
            raise InterruptedError("checkpoint_rejected")

    if checkpoint is None:
        state["prior"] = deepcopy(prior or [])
        persist("ready")
    while state["stage"] != "completed":
        if state["stage"] == "tool_requested":
            action = state.pop("action")
            _check(guard)
            started = monotonic()
            try:
                page = tools.execute(
                    task_id,
                    len(calls),
                    as_of,
                    _SCOPE,
                    action["tool"],
                    action["arguments"],
                    snapshot,
                )
                if (monotonic() - started) * 1000 > tools.FINANCIALS.timeout_ms:
                    raise ValueError("tool_timeout")
            except ValueError as exc:
                state["error"] = str(exc)
                persist("blocked")
                raise
            pages.append(
                {
                    "tool": action["tool"],
                    "call_id": page["call_id"],
                    "source_ids": page["source_ids"],
                    "status": page["status"],
                }
            )
            records.extend(page["records"])
            state["cursor"] = page["next_cursor"]
            persist("tool_result")
            continue

        if len(calls) >= _MAX_TURNS:
            state["error"] = "turn_limit"
            persist("blocked")
            raise ValueError("turn_limit")
        request = model.context(question, as_of, deepcopy(records), state["cursor"])
        prior_context = deepcopy(state.get("prior", []))
        request["INTENTIONS"]["prior_research"] = prior_context
        # Simulated context uses characters; reserve room for the response.
        while (
            prior_context
            and len(json.dumps(request, ensure_ascii=False)) + 512 > config.context_limit
        ):
            prior_context.pop()
        _check(guard)
        started = monotonic()
        call: Object = {"turn": len(calls) + 1, "input_tokens": None, "output_tokens": None}
        calls.append(call)
        try:
            try:
                reply = model.simulate(config, request)
            except TimeoutError:
                raise ValueError("model_timeout") from None
            _check(guard)
            if (monotonic() - started) * 1000 > config.timeout_ms:
                raise ValueError("model_timeout")
            for key, count in (
                ("input_tokens", reply.input_tokens),
                ("output_tokens", reply.output_tokens),
            ):
                if type(count) is int and 0 <= count <= config.context_limit:
                    call[key] = count
            action = model.parse(reply.text)
            if "tool" in action:
                cursor = tools.authorize(action["tool"], action["arguments"], _SCOPE)
                if cursor != state["cursor"]:
                    raise ValueError("no_progress" if cursor <= len(records) else "invalid_cursor")
                state["action"] = action
                stage = "tool_requested"
            else:
                if state["cursor"] is not None or action["source_ids"] != [
                    r["source_id"] for r in records
                ]:
                    raise ValueError("invalid_evidence")
                state["conclusion"] = action
                stage = "completed"
            call["status"] = "ok"
        except ValueError as exc:
            state["error"] = call["status"] = str(exc)
            stage = "blocked"
        call["duration_ms"] = int((monotonic() - started) * 1000)
        persist(stage)
        if stage == "blocked":
            raise ValueError(state["error"])

    _check(guard)
    return {
        **state["conclusion"],
        "as_of": as_of,
        "mode": "OFFLINE",
        "evidence": records,
        "model": config.model,
        "cost": state["cost"],
        "tools": sorted({page["tool"] for page in pages}),
        "missing": "未接入真实市场数据",
        "uncertainty": "虚构样本不能外推",
    }
