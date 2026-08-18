"""Admin/debug endpoints."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/admin")


def set_dependencies(audit, budget, registry) -> None:
    router.state = {"audit": audit, "budget": budget, "registry": registry}  # type: ignore[attr-defined]


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
async def version() -> dict[str, str]:
    """Identity of the console bundle currently on disk.

    The console is a PWA, so a service worker will happily serve a cached build
    after the server has been updated — new features appear to be missing
    entirely. The client compares this against what it started with and reloads
    itself when they diverge.
    """
    from pathlib import Path
    import re

    index = Path("apps/pwa/dist/index.html")
    if not index.exists():
        return {"build": "dev"}
    html = index.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"assets/index-([A-Za-z0-9_-]+)\.js", html)
    return {"build": match.group(1) if match else "unknown"}


@router.get("/tools")
async def tools() -> list[dict]:
    reg = router.state["registry"]  # type: ignore[attr-defined]
    return [t.model_dump() for t in reg.all_tools()]


@router.get("/audit/recent")
async def recent(limit: int = 50) -> list[dict]:
    audit = router.state["audit"]  # type: ignore[attr-defined]
    return audit.recent(limit=limit)


@router.get("/budget/today")
async def budget_today() -> dict[str, float]:
    audit = router.state["audit"]  # type: ignore[attr-defined]
    budget = router.state["budget"]  # type: ignore[attr-defined]
    return {
        "spent_today_usd": audit.daily_spend(),
        "task_spent_usd": budget.task_spent,
        "daily_limit_usd": budget.config.daily_usd,
        "per_task_limit_usd": budget.config.per_task_usd,
    }
