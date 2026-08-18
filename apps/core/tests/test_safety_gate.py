import time

import pytest
from jarvis_core.safety.audit import AuditLog
from jarvis_core.safety.budget import BudgetTracker
from jarvis_core.safety.gate import GateDecision, SafetyGate
from jarvis_core.settings import (
    SafetyBudget,
    SafetyConfig,
    SafetyConfirmations,
    SafetyFilesystem,
    SafetyLoops,
    SafetyShell,
)
from jarvis_shared import ToolSpec


@pytest.fixture
def safety_cfg(tmp_path):
    return SafetyConfig(
        shell=SafetyShell(
            deny=["format ", "rm -rf /", "diskpart"],
            deny_path_prefixes=["C:\\Windows\\System32"],
            confirm=["pip install"],
            confirm_path_prefixes=[],
        ),
        filesystem=SafetyFilesystem(
            read_roots=[str(tmp_path)],
            write_roots=[str(tmp_path)],
        ),
        budget=SafetyBudget(daily_usd=10, per_task_usd=2, confirm_over_usd=0.5),
        loops=SafetyLoops(max_iterations_per_task=30, max_same_tool_calls=3, cooldown_after_failures=3),
        confirmations=SafetyConfirmations(default_session_scope_seconds=60),
    )


@pytest.fixture
def gate(tmp_path, safety_cfg):
    audit = AuditLog(str(tmp_path / "audit.db"))
    budget = BudgetTracker(audit=audit, config=safety_cfg.budget)
    return SafetyGate(config=safety_cfg, budget=budget)


def _shell_tool():
    return ToolSpec(
        name="run_shell",
        description="run shell",
        input_schema={"type": "object"},
        risk="high",
        requires_confirmation=True,
        server="pc-control",
    )


def test_denies_format(gate):
    res = gate.evaluate(_shell_tool(), {"command": "format c:"}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.block
    assert "denied" in res.reason


def test_denies_system32_path(gate):
    res = gate.evaluate(
        _shell_tool(),
        {"command": "copy foo.dll C:\\Windows\\System32\\bar.dll"},
        now=time.time(),
        session_id="s1",
    )
    assert res.decision == GateDecision.block


def test_confirms_pip_install(gate):
    res = gate.evaluate(_shell_tool(), {"command": "pip install requests"}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.require_confirmation


def test_confirms_high_risk_by_default(gate):
    res = gate.evaluate(_shell_tool(), {"command": "echo hi"}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.require_confirmation


def test_low_risk_tool_approves(gate):
    tool = ToolSpec(
        name="screenshot",
        description="ss",
        input_schema={"type": "object"},
        risk="low",
        server="pc-control",
    )
    res = gate.evaluate(tool, {}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.approve


def test_loop_detector(gate):
    tool = ToolSpec(
        name="screenshot",
        description="ss",
        input_schema={"type": "object"},
        risk="low",
        server="pc-control",
    )
    for _ in range(3):
        assert gate.evaluate(tool, {"monitor": 0}, now=time.time(), session_id="s1").decision == GateDecision.approve
    # 4th call with same args -> block
    res = gate.evaluate(tool, {"monitor": 0}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.block


def test_session_approval_expires(gate):
    tool = _shell_tool()
    gate.grant_session_approval("s1", "pc-control", "run_shell", scope_seconds=60)
    res = gate.evaluate(tool, {"command": "echo hi"}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.approve


def test_filesystem_write_outside_allowlist(gate):
    tool = ToolSpec(name="write_file", description="w", input_schema={"type": "object"}, risk="medium", server="fs")
    res = gate.evaluate(tool, {"path": "C:\\Windows\\notes.txt"}, now=time.time(), session_id="s1")
    assert res.decision == GateDecision.block
