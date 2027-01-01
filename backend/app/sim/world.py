"""Deterministic ticket simulator world and per-ticket tool surface (P1.4)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path
import random
import re
from typing import Any

from app.config import get_settings
from app.sim.catalog import ACTIONS, DIAGNOSTICS
from app.sim.ground_truth import FAMILIES, GT, PARAM_RULES, load_ground_truth

SERVICES: tuple[str, ...] = (
    "auth",
    "api-gateway",
    "billing",
    "storage",
    "notifications",
    "webhooks",
    "reports",
    "flags",
)

_BENIGN_WARN_DETAILS: tuple[str, str] = (
    "certificate expires in 80 days",
    "replication lag 2s",
)

_BASE_TS = datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc)


def _ticket_num(ticket_id: str) -> int:
    match = re.search(r"(\d+)$", ticket_id)
    if not match:
        raise ValueError(f"Invalid ticket_id format: {ticket_id!r}")
    return int(match.group(1))


def _parse_log_line(raw: str, ts: str) -> dict[str, str]:
    parts = raw.split(" ", 2)
    if len(parts) < 3:
        return {"ts": ts, "service": "system", "level": "INFO", "message": raw}
    return {
        "ts": ts,
        "service": parts[0],
        "level": parts[1],
        "message": parts[2],
    }


def _normalize_scalar(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned == "true":
            return True
        if cleaned == "false":
            return False
        if cleaned.isdigit():
            return int(cleaned)
        return cleaned
    return value


def _normalize(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k).strip().lower(): _normalize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_normalize(item) for item in obj]
    return _normalize_scalar(obj)


class TicketWorld:
    """Customer-bound deterministic simulator state for a single ticket run."""

    def __init__(
        self,
        *,
        seed: int,
        ticket: dict[str, Any],
        account: dict[str, Any],
        gt: GT,
        noise_pool: list[str],
        global_deploys: list[dict[str, str]],
    ) -> None:
        self._seed = seed
        self._ticket = ticket
        self._account = account
        self._gt = gt
        self._family = FAMILIES[gt["family_id"]]
        self.calls: int = 0
        self.applied: list[dict[str, Any]] = []

        rng = random.Random(seed + _ticket_num(ticket["ticket_id"]))

        # Build 40-line log corpus: 2 family signals + 38 noise lines
        raw_lines = [s.format(**account) for s in self._family.signals]
        if len(noise_pool) >= 38:
            raw_lines.extend(rng.sample(noise_pool, 38))
        else:
            raw_lines.extend(rng.choices(noise_pool, k=38))
        rng.shuffle(raw_lines)
        self._logs: list[dict[str, str]] = [
            _parse_log_line(
                line,
                (_BASE_TS - timedelta(minutes=(len(raw_lines) - idx) * 2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            for idx, line in enumerate(raw_lines)
        ]

        # Build deploys: global decoys + optional family deploy_hint
        self._deploys: list[dict[str, str]] = [dict(d) for d in global_deploys]
        if self._family.deploy_hint:
            self._deploys.append(
                {
                    "ts": "2026-12-28T11:15:00Z",
                    "service": self._family.service,
                    "description": self._family.deploy_hint.format(**account),
                }
            )

        # Build feature flags
        self._flags: dict[str, bool | int | str] = {
            "billing_proration": True,
            "notif_sandbox_mode": False,
            "new_dashboard": 100,
        }
        self._flags.update(self._family.flags)

        # Build service status: one decoy degraded for 1 in 3 tickets
        self._service_status: dict[str, str] = {svc: "operational" for svc in SERVICES}
        if _ticket_num(ticket["ticket_id"]) % 3 == 0:
            decoy_services = [svc for svc in SERVICES if svc != self._family.service]
            degraded = rng.choice(decoy_services)
            self._service_status[degraded] = "degraded"

        # Choose 2 deterministic decoy diagnostics to return warn
        other_diags = sorted(name for name in DIAGNOSTICS if name != self._family.confirm_diag)
        chosen_warns = rng.sample(other_diags, 2)
        self._warn_details: dict[str, str] = {
            chosen_warns[0]: _BENIGN_WARN_DETAILS[0],
            chosen_warns[1]: _BENIGN_WARN_DETAILS[1],
        }

    def search_logs(self, query: str, limit: int = 20) -> list[dict]:
        """Search the 40-line ticket log corpus by query tokens (length >= 3)."""
        self.calls += 1
        tokens = [tok for tok in re.findall(r"[a-zA-Z0-9_-]+", (query or "").lower()) if len(tok) >= 3]
        if not tokens:
            return [dict(row) for row in self._logs[-limit:]]
        matches = [
            dict(row)
            for row in self._logs
            if any(tok in f"{row['service']} {row['level']} {row['message']}".lower() for tok in tokens)
        ]
        if not matches:
            return [dict(row) for row in self._logs[-limit:]]
        return matches[:limit]

    def get_account(self) -> dict:
        """Return public customer account fields for the bound ticket."""
        self.calls += 1
        return copy.deepcopy(self._account)

    def get_feature_flags(self) -> dict[str, bool | int | str]:
        """Return current feature flag state for the bound account."""
        self.calls += 1
        return dict(self._flags)

    def get_recent_deploys(self, service: str = "") -> list[dict]:
        """Return recent deployments, optionally filtered by service name."""
        self.calls += 1
        if not service:
            return [dict(d) for d in self._deploys]
        target = service.strip().lower()
        return [dict(d) for d in self._deploys if d["service"].lower() == target]

    def get_service_status(self) -> dict[str, str]:
        """Return current status of Acme Cloud services."""
        self.calls += 1
        return dict(self._service_status)

    def run_diagnostic(self, name: str) -> dict:
        """Run a named diagnostic check against the bound ticket environment."""
        self.calls += 1
        if name not in DIAGNOSTICS:
            return {"error": "unknown diagnostic", "available": sorted(DIAGNOSTICS)}
        if name == self._family.confirm_diag:
            return {"name": name, "status": "fail", "detail": self._family.fail_detail}
        if name in self._warn_details:
            return {"name": name, "status": "warn", "detail": self._warn_details[name]}
        return {"name": name, "status": "pass", "detail": "no issues found"}

    def apply_fix(self, action: str, params: dict) -> dict:
        """Record a remediation action without revealing whether it resolves the fault."""
        if action not in ACTIONS:
            return {"applied": False, "message": "unknown action"}
        provided = params if isinstance(params, dict) else {}
        required_keys = set(ACTIONS[action]["params"].keys())
        if not required_keys.issubset(provided.keys()):
            missing = sorted(required_keys - set(provided.keys()))
            return {"applied": False, "message": f"missing required params: {', '.join(missing)}"}
        self.applied.append({"action": action, "params": copy.deepcopy(provided)})
        return {"applied": True, "message": "action executed"}

    def check_resolved(self) -> bool:
        """Verifier-only check: returns True iff the last applied fix matches ground truth."""
        if not self.applied:
            return False
        last = self.applied[-1]
        if last["action"] != self._gt["action"]:
            return False
        expected_params = PARAM_RULES[self._gt["param_rule"]](self._account)
        return _normalize(last["params"]) == _normalize(expected_params)


class World:
    """Immutable loaded dataset backing per-ticket simulator instances."""

    def __init__(
        self,
        *,
        seed: int,
        customers: dict[str, dict[str, Any]],
        tickets: dict[str, dict[str, Any]],
        ground_truth: dict[str, GT],
        noise_pool: list[str],
        global_deploys: list[dict[str, str]],
    ) -> None:
        self.seed = seed
        self._customers = customers
        self._tickets = tickets
        self._ground_truth = ground_truth
        self._noise_pool = noise_pool
        self._global_deploys = global_deploys

    @classmethod
    def load(cls, data_dir: Path | str) -> "World":
        """Load world_seed.json, tickets.jsonl, and ground_truth.json from data_dir."""
        base = Path(data_dir)
        seed_data = json.loads((base / "world_seed.json").read_text(encoding="utf-8"))
        customers = {c["customer_id"]: c for c in seed_data["customers"]}

        tickets: dict[str, dict[str, Any]] = {}
        for line in (base / "tickets.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                tickets[row["ticket_id"]] = row

        gt = load_ground_truth(base / "ground_truth.json")
        return cls(
            seed=int(seed_data["seed"]),
            customers=customers,
            tickets=tickets,
            ground_truth=gt,
            noise_pool=list(seed_data["noise_pool"]),
            global_deploys=list(seed_data["global_deploys"]),
        )

    def public_ticket(self, ticket_id: str) -> dict[str, str]:
        """Return only the 4 public fields for a ticket."""
        row = self._tickets[ticket_id]
        return {
            "ticket_id": row["ticket_id"],
            "subject": row["subject"],
            "body": row["body"],
            "customer_id": row["customer_id"],
        }

    def for_ticket(self, ticket_id: str) -> TicketWorld:
        """Create a fresh mutable TicketWorld instance for ticket_id."""
        ticket = self._tickets[ticket_id]
        account = self._customers[ticket["customer_id"]]
        gt = self._ground_truth[ticket_id]
        return TicketWorld(
            seed=self.seed,
            ticket=ticket,
            account=account,
            gt=gt,
            noise_pool=self._noise_pool,
            global_deploys=self._global_deploys,
        )


@lru_cache
def get_world() -> World:
    """Return the cached World singleton loaded from settings.DATA_DIR."""
    return World.load(get_settings().DATA_DIR)
