"""Spending gate. Tracks per-task and per-day $ spent; blocks if over budget."""

from __future__ import annotations

from dataclasses import dataclass

from ..settings import SafetyBudget
from .audit import AuditLog


@dataclass
class BudgetTracker:
    audit: AuditLog
    config: SafetyBudget
    task_spent: float = 0.0

    def reset_task(self) -> None:
        self.task_spent = 0.0

    def add(self, usd: float) -> None:
        self.task_spent += usd

    def would_exceed(self, prospective_usd: float) -> tuple[bool, str]:
        if self.task_spent + prospective_usd > self.config.per_task_usd:
            return True, f"per-task budget exceeded ({self.config.per_task_usd:.2f} USD)"
        daily = self.audit.daily_spend()
        if daily + prospective_usd > self.config.daily_usd:
            return True, f"daily budget exceeded ({self.config.daily_usd:.2f} USD, spent {daily:.2f})"
        return False, ""

    def needs_confirmation(self, prospective_usd: float) -> bool:
        return prospective_usd >= self.config.confirm_over_usd
