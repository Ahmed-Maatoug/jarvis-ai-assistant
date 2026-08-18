"""Interactive REPL for Jarvis — Phase 1 test harness.

Usage:
  uv run --package jarvis-core jarvis-cli
  (or: uv run --package jarvis-core python -m jarvis_core.cli)

Type text, hit Enter, watch Jarvis reason + call tools + reply.
"""

from __future__ import annotations

import asyncio
import sys

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from rich.panel import Panel

from . import logging as jlog
from .llm.claude_cli_provider import write_mcp_config
from .llm.factory import build_router
from .llm.router import init_router
from .mcp.registry import MCPRegistry
from .orchestrator import Orchestrator
from .safety.audit import AuditLog
from .safety.budget import BudgetTracker
from .safety.gate import SafetyGate
from .session.memory import ConversationMemory
from .settings import load

console = Console()


async def _run() -> None:
    env, cfg, safety = load()
    jlog.configure(level="WARNING", json=False)

    mcp_cfg_path = write_mcp_config(cfg.mcp.servers, "data/mcp-servers.json")
    router = build_router(env, cfg, mcp_config_path=mcp_cfg_path)
    if not router.providers:
        console.print(
            "[red]No LLM provider available.[/red]\n"
            "Either install the Claude CLI (npm i -g @anthropic-ai/claude-code) and run "
            "[cyan]claude[/cyan] once to sign in, or set ANTHROPIC_API_KEY in .env."
        )
        sys.exit(1)
    init_router(router)

    registry = MCPRegistry(cfg.mcp)
    try:
        await registry.start_all()
        console.print(f"[green]MCP servers up:[/green] {list(registry.clients.keys())}")
    except Exception as exc:  # noqa: BLE001
        console.print(f"[yellow]MCP startup warning:[/yellow] {exc}")

    audit = AuditLog(cfg.logging.audit_db)
    budget = BudgetTracker(audit=audit, config=safety.budget)
    gate = SafetyGate(config=safety, budget=budget)
    memory = ConversationMemory(window=cfg.session.rolling_window_turns)
    orch = Orchestrator(
        router=router, registry=registry, memory=memory, audit=audit, budget=budget,
        gate=gate, session_cfg=cfg.session, safety_cfg=safety,
    )

    async def on_text(delta: str) -> None:
        console.print(delta, end="", markup=False, highlight=False)

    async def on_confirm(req) -> str:
        console.print()
        console.print(Panel.fit(
            f"[bold yellow]Confirm[/bold yellow] {req.tool} on {req.server}\n"
            f"args: {req.args}\nreason: {req.reason}",
            border_style="yellow",
        ))
        session = PromptSession()
        choice = await session.prompt_async("[y]es / [n]o / [s]ession-approve? ")
        return {"y": "approve", "s": "approve_session"}.get(choice.strip().lower()[:1], "deny")

    session = PromptSession()
    console.print("[bold cyan]Jarvis CLI[/bold cyan] — type your request. Ctrl+D to quit.")
    routed = router.route("general")
    console.print(
        f"[dim]session={orch.session_id[:8]}  provider={router.active_name}  model={routed.model}[/dim]"
    )

    try:
        with patch_stdout():
            while True:
                try:
                    text = await session.prompt_async("\n> ")
                except (EOFError, KeyboardInterrupt):
                    break
                text = (text or "").strip()
                if not text:
                    continue
                if text in ("/quit", "/exit"):
                    break
                if text == "/tools":
                    for t in registry.all_tools():
                        console.print(f"  [cyan]{t.server}.{t.name}[/cyan] risk={t.risk} — {t.description}")
                    continue
                if text == "/cost":
                    console.print(f"today: ${audit.daily_spend():.4f}  task: ${budget.task_spent:.4f}")
                    continue

                console.print("[dim]jarvis:[/dim] ", end="")
                try:
                    result = await orch.handle(text, on_text=on_text, on_confirm=on_confirm)
                    console.print()
                    console.print(
                        f"[dim](tokens in/out: {result.input_tokens}/{result.output_tokens}  "
                        f"cost: ${result.cost_usd:.5f}  stop: {result.stop_reason})[/dim]"
                    )
                except Exception as exc:  # noqa: BLE001
                    console.print(f"\n[red]error: {exc}[/red]")
    finally:
        await registry.stop_all()
        console.print("\n[dim]bye.[/dim]")


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
