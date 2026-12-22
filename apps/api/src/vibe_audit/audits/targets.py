"""Which submitted hosts an audit may contact, decided once per audit for every agent.

A host is open only when testing it is authorized (unexpired, not revoked) and its owner has
proven control, and the proof is still served when the audit runs. The proof is fetched once
per audit; every agent that contacts the host sees the same answer.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from vibe_audit.analysis import probes
from vibe_audit.applications.models import HostVerification, TestAuthorization

if TYPE_CHECKING:
    from vibe_audit.audits.pipeline import Pipeline


@dataclass(frozen=True)
class Gate:
    host: str
    locator: str
    base: str  # scheme://host[:port] to contact
    reason: str | None  # None when the host may be contacted

    @property
    def open(self) -> bool:
        return self.reason is None


def gate(p: "Pipeline", entry: dict) -> Gate:
    host = entry["host"]
    if host in p.gates:
        return p.gates[host]
    allow_loopback = p.settings.probe_allow_loopback
    base = probes.target_base(entry["locator"], allow_loopback=allow_loopback)
    reason = _closed(p, host)
    if reason is None:
        verification = p.db.scalar(
            select(HostVerification).where(
                HostVerification.application_id == p.audit.application_id,
                HostVerification.host == host,
            )
        )
        with p.probers({host}) as prober:
            problem = probes.check_token(prober, base, verification.token)
        if problem:
            reason = f"Proof of control failed at audit time: {problem}."
            p.progress(f"Skipped {host}: proof of control failed ({problem}).", level="warn")
        else:
            p.progress(f"Proof of control confirmed for {host}.")
    result = p.gates[host] = Gate(host, entry["locator"], base, reason)
    return result


def _closed(p: "Pipeline", host: str) -> str | None:
    authorized = p.db.scalar(
        select(TestAuthorization.id).where(
            TestAuthorization.application_id == p.audit.application_id,
            TestAuthorization.target_host == host,
            TestAuthorization.revoked_at.is_(None),
            TestAuthorization.expires_at > datetime.now(UTC),
        )
    )
    if not authorized:
        return "Testing of this host is not authorized, or consent ended."
    proven = p.db.scalar(
        select(HostVerification.id).where(
            HostVerification.application_id == p.audit.application_id,
            HostVerification.host == host,
        )
    )
    if not proven:
        return "Control of this host has not been proven."
    return None
