"""Policy checks and human-in-the-loop approval gates."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from openpipe.models import ApprovalRequest, PipelineSpec
from openpipe.storage import OpenPipeStore


DESTRUCTIVE_SQL_KEYWORDS = ("DROP DATABASE", "DROP SCHEMA", "TRUNCATE", "DELETE FROM")


@dataclass
class PolicyDecision:
    allowed: bool
    requires_approval: bool = False
    reason: str = ""
    approval: ApprovalRequest | None = None


class GovernanceEngine:
    """Evaluates agent actions against workspace & pipeline policies."""

    def __init__(self, store: OpenPipeStore) -> None:
        self.store = store

    def check_code_patch(
        self,
        spec: PipelineSpec,
        action_type: str,
        summary: str,
        diff_preview: str,
        payload: dict[str, Any],
    ) -> PolicyDecision:
        settings = self.store.paths.load_settings()
        global_gate = bool(settings.get("auto_heal_requires_approval", False))
        needs_approval = global_gate or spec.auto_heal == "require_approval"

        if spec.auto_heal == "disabled" and action_type == "auto_heal":
            self.store.record_audit(
                actor=f"agent:{spec.id}",
                action=action_type,
                outcome="denied",
                pipeline_id=spec.id,
                details={"reason": "Auto-heal disabled on pipeline"},
            )
            return PolicyDecision(allowed=False, reason="Auto-heal is disabled for this pipeline.")

        if needs_approval:
            approval = ApprovalRequest(
                id=f"apr_{uuid.uuid4().hex[:10]}",
                pipeline_id=spec.id,
                action_type=action_type,
                summary=summary,
                diff_preview=diff_preview,
                payload=payload,
            )
            self.store.save_approval(approval)
            self.store.record_audit(
                actor=f"agent:{spec.id}",
                action=action_type,
                outcome="pending_approval",
                pipeline_id=spec.id,
                details={"approval_id": approval.id, "summary": summary},
            )
            return PolicyDecision(
                allowed=False,
                requires_approval=True,
                reason="Queued for human approval by governance policy.",
                approval=approval,
            )

        self.store.record_audit(
            actor=f"agent:{spec.id}",
            action=action_type,
            outcome="allowed",
            pipeline_id=spec.id,
            details={"summary": summary},
        )
        return PolicyDecision(allowed=True, reason="Allowed by auto-approve policy.")

    def check_sql_safety(self, sql: str) -> PolicyDecision:
        upper = sql.upper()
        for kw in DESTRUCTIVE_SQL_KEYWORDS:
            if kw in upper:
                return PolicyDecision(
                    allowed=False,
                    reason=f"Blocked potentially destructive SQL statement containing '{kw}'.",
                )
        return PolicyDecision(allowed=True)
