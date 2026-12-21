"""Runs one audit: profile the submitted sources, map them, interpret, record.

The orchestrator is deterministic code. Milestone 2 has one agent, Network; the other agents
are not run, and the audit's coverage says so rather than implying a clean result.
"""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel
from sqlalchemy import String, delete, select, update
from sqlalchemy.orm import Session

from vibe_audit.analysis import network, sources
from vibe_audit.analysis.browser import Runner
from vibe_audit.analysis.profile import build_profile
from vibe_audit.analysis.rules import RULES
from vibe_audit.audits.chief import ChiefAgent
from vibe_audit.audits.functional import FunctionalAgent
from vibe_audit.audits.models import (
    ACTIVE_STATES,
    AgentRun,
    Audit,
    AuditProgress,
    Component,
    ComponentEdge,
    EvidenceRecord,
    FindingEvidence,
    FindingRecord,
)
from vibe_audit.audits.product import ProductAgent
from vibe_audit.audits.security import SecurityAgent
from vibe_audit.contracts import (
    AgentId,
    AgentResult,
    CoverageItem,
    Evidence,
    EvidenceMethod,
    Finding,
    Observation,
)
from vibe_audit.core.crypto import DecryptionError
from vibe_audit.core.errors import AppError
from vibe_audit.core.settings import Settings, get_settings
from vibe_audit.improvements import outcomes
from vibe_audit.jobs.models import Job
from vibe_audit.jobs.queue import RetryableError
from vibe_audit.llm.gateway import (
    BudgetExhausted,
    Gateway,
    ModelFailed,
    ModelUnavailable,
    Task,
    get_gateway,
)
from vibe_audit.net.guarded import Prober, make_prober
from vibe_audit.storage.objects import ObjectStore, get_object_store

log = logging.getLogger(__name__)

JOB_KIND = "audit.run"
CONFIG_VERSION = "m6.0"
READER = "vibe-audit/source-reader"
CACHE_PREFIX = "repository-cache"


class Cancelled(Exception):
    pass


class OutOfTime(Exception):
    pass


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _file_sha256(file) -> str:
    hasher = hashlib.sha256()
    while chunk := file.read(1024 * 1024):
        hasher.update(chunk)
    file.seek(0)
    return hasher.hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


class ComponentNote(BaseModel):
    id: str
    description: str


class Interpretation(BaseModel):
    summary: str
    components: list[ComponentNote]


INTERPRETATION_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "components": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "description": {"type": "string"}},
                "required": ["id", "description"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "components"],
    "additionalProperties": False,
}
INTERPRETATION_INSTRUCTIONS = (
    "Below is a map of an application's components and connections, found by static analysis of "
    "its source code, plus the findings recorded against it. Write a plain-language summary of "
    "how the application communicates (at most 120 words), then one sentence describing the role "
    "of each component you can describe from the data, using its id. Say when something is "
    "unclear. Do not mention components that are not in the data."
)


class Pipeline:
    def __init__(
        self,
        db: Session,
        audit_id: UUID,
        *,
        settings: Settings,
        store: ObjectStore,
        gateway: Gateway,
        github: Callable[[], httpx.Client],
        osv: Callable[[], httpx.Client] | None = None,
        probers: Callable[[set[str]], Prober] | None = None,
        browsers: Callable[[str], Runner] | None = None,
    ):
        self.db, self.audit_id = db, audit_id
        self.settings, self.store, self.gateway, self.github = settings, store, gateway, github
        self.osv = osv or _osv_client(settings)
        self.probers = probers or (lambda scope: make_prober(scope, settings))
        self.browsers = browsers or (
            lambda base: Runner(
                base,
                allow_loopback=settings.probe_allow_loopback,
                channel=settings.browser_channel,
                step_timeout_ms=settings.journey_step_timeout_ms,
                journey_seconds=settings.journey_max_seconds,
            )
        )
        self.runs: list[AgentRun] = []
        self.gates: dict = {}  # host -> targets.Gate, decided once per audit
        self.started = time.monotonic()

    # --- bookkeeping -------------------------------------------------------------------------

    def progress(self, message: str, *, level: str = "info", agent: str | None = None) -> None:
        self.db.add(
            AuditProgress(
                workspace_id=self.audit.workspace_id,
                audit_id=self.audit.id,
                agent=agent,
                level=level,
                message=message,
            )
        )
        self.db.commit()

    def checkpoint(self, stage: str) -> None:
        """Between stages: honour cancellation and the time budget, then move on."""
        cancel = self.db.scalar(select(Audit.cancel_requested).where(Audit.id == self.audit.id))
        if cancel:
            raise Cancelled
        limit = self.audit.budget.get("max_seconds", self.settings.audit_max_seconds)
        if self.audit.started_at and (_now() - self.audit.started_at).total_seconds() > limit:
            raise OutOfTime
        self.audit.stage = stage
        self.db.commit()

    def finish(self, state: str, error: str | None = None) -> None:
        self.audit.state, self.audit.error, self.audit.finished_at = state, error, _now()
        for run in self.runs:
            if run.state == "running":
                run.state = "complete" if state == "complete" else state
                run.finished_at = _now()
        self.db.commit()
        if state == "complete":
            # An improvement cycle waiting on this audit gets its outcomes now.
            try:
                outcomes.settle(self.db, self.audit)
            except Exception:
                self.db.rollback()
                log.exception("audit %s: improvement outcomes could not be decided", self.audit.id)

    # --- the run -----------------------------------------------------------------------------

    def run(self) -> None:
        audit = self.db.get(Audit, self.audit_id)
        if audit is None or audit.state not in ACTIVE_STATES:
            return  # deleted or already finished: nothing to do
        self.audit, self.run = audit, None
        if audit.cancel_requested:
            self.progress("Cancelled at your request.", level="warn")
            self.finish("cancelled")
            return
        audit.state, audit.started_at = "running", audit.started_at or _now()
        self.db.commit()
        try:
            self._execute()
        except Cancelled:
            self.db.rollback()
            self.progress("Cancelled at your request.", level="warn")
            self.finish("cancelled")
        except OutOfTime:
            self.db.rollback()
            self.progress("Stopped: the audit ran past its time limit.", level="error")
            self.finish("failed", "The audit ran past its time limit.")
        except RetryableError as exc:
            self.db.rollback()
            self.progress(
                f"A temporary problem stopped this attempt ({exc}). Retrying.", level="warn"
            )
            raise
        except Exception:
            self.db.rollback()
            log.exception("audit %s failed", self.audit_id)
            stage = self.audit.stage or "start"
            self.progress(f"Internal error during {stage}. The audit stopped.", level="error")
            self.finish("failed", f"Internal error during {stage}.")

    def _execute(self) -> None:
        audit = self.audit
        # A retried attempt starts clean; model calls survive it and keep counting.
        self.db.execute(delete(AgentRun).where(AgentRun.audit_id == audit.id))
        self.db.commit()
        self.run = self.start_run(AgentId.NETWORK)
        # Files from an earlier attempt (journey traces, screenshots) go with its records.
        self.store.prune(f"audits/{audit.id}", 0)
        self.progress(
            "Audit started. Four agents run in this version: Network, Security, Functional "
            "and Product."
        )

        self.checkpoint("profiling")
        code, notes, read_evidence = self._read_sources()

        self.checkpoint("investigating")
        smap = network.SourceMap()
        for label, files, profile, _stats in code:
            network.scan_files(smap, profile, label, files)
        network.link_client_calls(smap)
        self.progress(
            f"Mapped {sum(n.kind == 'endpoint' for n in smap.nodes.values())} endpoints, "
            f"{len(smap.nodes)} components and {len(smap.edges)} connections from "
            f"{smap.files_scanned} files"
            + (
                f"; left out {smap.test_files_skipped} test files."
                if smap.test_files_skipped
                else "."
            ),
            agent="network",
        )
        coverage = self._coverage(bool(code), notes, smap.test_files_skipped)
        self._record(smap, read_evidence, coverage)

        self.checkpoint("interpreting")
        self._interpret(coverage)
        self.run.coverage = [c.model_dump() for c in coverage]
        self.run.state, self.run.finished_at = "complete", _now()
        self.db.commit()

        self.checkpoint("security")
        self._isolated("Security", lambda: SecurityAgent(self).execute(code, audit.snapshot))

        self.checkpoint("functional")
        self._isolated(
            "Functional", lambda: FunctionalAgent(self).execute(audit.snapshot, audit.inputs or {})
        )

        self.checkpoint("product")
        self._isolated(
            "Product", lambda: ProductAgent(self).execute(audit.snapshot, audit.inputs or {})
        )

        self.checkpoint("reconciling")
        ChiefAgent(self).execute()

        self.checkpoint("reporting")
        self.progress(
            "Audit complete. Four agents ran, and the Chief agent reconciled and scored their "
            "results."
        )
        self.finish("complete")

    def _isolated(self, name: str, work: Callable[[], None]) -> None:
        """One agent failing does not fail the audit: its run is marked failed, its dimension
        is not scored, and the other agents carry on. Cancellation and time limits still stop
        everything."""
        started = len(self.runs)
        try:
            work()
        except (Cancelled, OutOfTime, RetryableError):
            raise
        except Exception:
            self.db.rollback()
            log.exception("audit %s: the %s agent failed", self.audit_id, name)
            for run in self.runs[started:]:
                if run.state == "running":
                    run.state, run.finished_at = "failed", _now()
                    run.coverage = [
                        {
                            "check": f"{name} agent",
                            "performed": False,
                            "reason": "It stopped with an internal error; its results were "
                            "discarded.",
                        }
                    ]
            self.db.commit()
            self.progress(
                f"The {name} agent stopped with an internal error. Its results were discarded "
                "and its dimension is not scored; the other agents carry on.",
                level="error",
            )

    def model_budget(self) -> Decimal:
        """What is left of this audit's model budget is checked by the gateway; this is the cap."""
        return Decimal(str(self.audit.budget.get("model_usd", 0)))

    def start_run(self, agent: AgentId) -> AgentRun:
        attempts = self.db.scalar(
            select(Job.attempts).where(
                Job.kind == JOB_KIND, Job.payload["audit_id"].astext == str(self.audit.id)
            )
        )
        run = AgentRun(
            workspace_id=self.audit.workspace_id,
            audit_id=self.audit.id,
            agent=agent,
            state="running",
            attempt=attempts or 1,
            started_at=_now(),
        )
        self.db.add(run)
        self.db.commit()
        self.runs.append(run)
        return run

    # --- profiling ---------------------------------------------------------------------------

    def _read_sources(self):
        code: list[tuple[str, list[sources.SourceFile], Any, sources.ReadStats]] = []
        notes: list[str] = []
        evidence: list[tuple[EvidenceRecord, Evidence]] = []
        profiles = []
        for entry in self.audit.snapshot:
            kind, label = entry["kind"], entry["label"]
            if kind == "url":
                notes.append(
                    f"{label}: the Network agent reads source code only; the Security, "
                    "Functional and Product agents check live URLs that are authorized and "
                    "verified."
                )
                continue
            if kind == "document":
                notes.append(f"{label}: documents are not read by the Network agent.")
                continue
            self.progress(f"Reading {label}.", agent="network")
            try:
                file, artifact = self._open_code(entry)
            except FileNotFoundError:
                notes.append(f"{label}: the file was removed before the audit read it.")
                self.progress(f"{label} is no longer available; skipped.", level="warn")
                continue
            except DecryptionError:
                log.exception("audit %s: a stored source could not be decrypted", self.audit.id)
                notes.append(f"{label}: the stored file could not be decrypted.")
                self.progress(f"{label} could not be decrypted; skipped.", level="warn")
                continue
            except AppError as exc:
                notes.append(f"{label}: {exc.message}")
                self.progress(f"{label} was skipped: {exc.message}", level="warn")
                continue
            with file:
                try:
                    sources.check_archive(file)
                except AppError as exc:
                    notes.append(f"{label}: {exc.message}")
                    self.progress(f"{label} was skipped: {exc.message}", level="warn")
                    continue
                stats = sources.ReadStats()
                files = list(
                    sources.read_archive(
                        file,
                        max_file_bytes=self.settings.analysis_max_file_bytes,
                        max_total_bytes=self.settings.analysis_max_total_bytes,
                        stats=stats,
                    )
                )
            profile = build_profile(files)
            code.append((label, files, profile, stats))
            pinned = f" at commit {entry['commit_sha'][:12]}" if entry.get("commit_sha") else ""
            summary = (
                f"Read {stats.files_read} of {stats.files_total} files from {label}{pinned}. "
                f"Skipped: {stats.skipped_directory} in dependency or build folders, "
                f"{stats.skipped_type} not source code, {stats.skipped_large} too large, "
                f"{stats.skipped_secret_file} credential files (never read)"
                + (
                    f", {stats.skipped_link} symbolic links (never followed)."
                    if stats.skipped_link
                    else "."
                )
            )
            if stats.stopped_at_limit:
                summary += " Reading stopped at the size limit, so the map is incomplete."
                notes.append(f"{label}: reading stopped at the size limit.")
            evidence.append(self.evidence(READER, summary, [], artifact))
            profiles.append(
                {
                    "source": label,
                    "commit_sha": entry.get("commit_sha"),
                    "archive_sha256": artifact,
                    "files": stats.as_dict(),
                    "services": [s.as_dict() for s in profile.services if s.manifests],
                    "prisma_provider": profile.prisma_provider,
                    "unreadable_manifests": profile.unreadable_manifests,
                }
            )
            self.progress(summary, agent="network")
        self.audit.profile = {"sources": profiles}
        self.db.commit()
        if len(code) > 1:  # keep service names unique across sources
            for label, _, profile, _ in code:
                for service in profile.services:
                    service.name = f"{label} / {service.name}"
        return code, notes, evidence

    def _open_code(self, entry: dict):
        if entry["kind"] == "archive":
            return self.store.open(entry["storage_key"]), entry["sha256"]
        # Only public repositories can be added today, so one cached copy serves every workspace.
        # Private repositories (the GitHub App) must not share this cache across workspaces.
        days = self.settings.repository_cache_days
        name = f"{entry['label'].lower()}@{entry['commit_sha']}"
        key = f"{CACHE_PREFIX}/{hashlib.sha256(name.encode()).hexdigest()}"
        if days > 0:
            try:
                cached = self.store.open(key)
            except (FileNotFoundError, DecryptionError):
                pass  # download it again
            else:
                self.progress(
                    f"Using the copy of {entry['label']} downloaded for an earlier audit of "
                    "this commit.",
                    agent="network",
                )
                return cached, _file_sha256(cached)
        with self.github() as client:
            download = sources.download_github_archive(
                client,
                entry["label"],
                entry["commit_sha"],
                allowed_hosts=self.settings.github_download_hosts,
                max_bytes=self.settings.max_repository_bytes,
            )
        if days > 0:
            try:
                self.store.put(key, download.file)
                self.store.prune(CACHE_PREFIX, days * 86_400)
            except OSError:
                log.warning("could not keep a copy of %s", entry["label"], exc_info=True)
            download.file.seek(0)
        return download.file, download.sha256

    # --- recording ---------------------------------------------------------------------------

    def evidence(
        self,
        tool: str,
        summary: str,
        locations: list[dict],
        artifact: str | None = None,
        *,
        run: AgentRun | None = None,
        tool_version: str = network.TOOL_VERSION,
        method: EvidenceMethod = EvidenceMethod.STATIC_ANALYSIS,
    ) -> tuple[EvidenceRecord, Evidence]:
        record = EvidenceRecord(
            id=uuid4(),
            workspace_id=self.audit.workspace_id,
            audit_id=self.audit.id,
            agent_run_id=(run or self.run).id,
            method=method,
            tool=tool,
            tool_version=tool_version,
            summary=summary,
            locations=locations,
            sha256=artifact or _digest(locations),
            captured_at=_now(),
        )
        first = locations[0] if locations else None
        contract = Evidence(
            id=record.id,
            method=method,
            tool=tool,
            tool_version=tool_version,
            summary=summary,
            location=f"{first['path']}:{first['line']}" if first else None,
            artifact_sha256=record.sha256,
            captured_at=record.captured_at,
        )
        return record, contract

    def _coverage(self, has_code: bool, notes: list[str], tests: int = 0) -> list[CoverageItem]:
        static = [
            "API endpoints declared in source (Express-style routers, Next.js, FastAPI, Flask, "
            "Django URL patterns)",
            "Outbound HTTP calls with literal URLs",
            "Datastore drivers and third-party SDKs",
            "CORS configuration in source",
        ]
        items = [
            CoverageItem(
                check=check,
                performed=has_code,
                reason=None if has_code else "No readable source code was submitted.",
            )
            for check in static
        ]
        items += [
            CoverageItem(
                check="Router mount prefixes and URLs built at runtime",
                performed=False,
                reason="The extractor reads literal patterns only; paths are shown as declared.",
            ),
            CoverageItem(
                check="Runtime traffic capture",
                performed=False,
                reason="The Network agent does not capture traffic yet. Functional journey "
                "traces record the requests made during each journey.",
            ),
            CoverageItem(
                check="TLS, header and CORS probes of the live site",
                performed=False,
                reason="Done by the Security agent on authorized, verified hosts; see its "
                "coverage.",
            ),
        ]
        if tests:
            items.append(
                CoverageItem(
                    check=f"Test code ({tests} files)",
                    performed=False,
                    reason="Tests and mocks show how the code is checked, not how the application "
                    "communicates, so they are left out of the map.",
                )
            )
        items += [CoverageItem(check="Source read", performed=False, reason=n) for n in notes]
        return items

    def _record(self, smap, read_evidence, coverage: list[CoverageItem]) -> None:
        audit, run = self.audit, self.run
        evidence = list(read_evidence)
        ids: dict[str, UUID] = {}
        components: list[Component] = []
        for node in smap.nodes.values():
            locations = [loc.as_dict() for loc in node.locations]
            where = f"{locations[0]['path']}:{locations[0]['line']}"
            record, contract = self.evidence(
                network.TOOL, f"{node.name}: found at {where}", locations
            )
            evidence.append((record, contract))
            component = Component(
                id=uuid4(),
                workspace_id=audit.workspace_id,
                audit_id=audit.id,
                key=node.key,
                kind=node.kind,
                name=node.name,
                service=node.service,
                observed="static",
                detail=node.detail,
                evidence_id=record.id,
            )
            ids[node.key] = component.id
            components.append(component)
        edges: list[ComponentEdge] = []
        for edge in smap.edges.values():
            locations = [loc.as_dict() for loc in edge.locations]
            names = f"{smap.nodes[edge.source].name} to {smap.nodes[edge.target].name}"
            record, contract = self.evidence(
                network.TOOL,
                f"{names}: at {locations[0]['path']}:{locations[0]['line']}",
                locations,
            )
            evidence.append((record, contract))
            edges.append(
                ComponentEdge(
                    workspace_id=audit.workspace_id,
                    audit_id=audit.id,
                    source_id=ids[edge.source],
                    target_id=ids[edge.target],
                    kind=edge.kind,
                    observed="static",
                    detail=edge.detail,
                    evidence_id=record.id,
                )
            )

        findings: list[tuple[FindingRecord, Finding, UUID]] = []
        for issue in smap.issues.values():
            rule = RULES[issue.rule]
            locations = [loc.as_dict() for loc in issue.locations]
            record, contract = self.evidence(
                network.TOOL,
                f"{rule.title}: {locations[0]['path']}:{locations[0]['line']}",
                locations,
            )
            evidence.append((record, contract))
            component = smap.nodes[issue.component]
            description = rule.description
            if issue.rule == "NET-UNMATCHED-CALL":
                description += f" Call: {issue.detail['method']} {issue.detail['path']}."
            finding = Finding(
                id=uuid4(),
                agent=AgentId.NETWORK,
                rule=rule.id,
                title=rule.title,
                description=description,
                severity=rule.severity,
                verification=rule.verification,
                confidence=rule.confidence,
                observation=Observation.STATIC,
                component=component.name,
                impact=rule.impact,
                recommendation=rule.recommendation,
                evidence_ids=[record.id],
            )
            fingerprint = hashlib.sha256(
                f"{rule.id}|{issue.path}|{issue.component}".encode()
            ).hexdigest()
            row = FindingRecord(
                id=finding.id,
                workspace_id=audit.workspace_id,
                audit_id=audit.id,
                agent_run_id=run.id,
                agent=AgentId.NETWORK,
                rule=rule.id,
                fingerprint=fingerprint,
                title=rule.title,
                description=description,
                impact=rule.impact,
                recommendation=rule.recommendation,
                severity=rule.severity,
                verification=rule.verification,
                confidence=rule.confidence,
                observation=Observation.STATIC,
                component_id=ids[issue.component],
                subject=component.name[:300],
            )
            findings.append((row, finding, record.id))

        # The contract rejects results that break the evidence rules, before anything is saved.
        AgentResult(
            task_id=run.id,
            agent=AgentId.NETWORK,
            evidence=[c for _, c in evidence],
            findings=[f for _, f, _ in findings],
            coverage=coverage,
        )
        self.db.add_all([r for r, _ in evidence])
        self.db.flush()
        self.db.add_all(components)
        self.db.flush()
        self.db.add_all(edges)
        for row, _, evidence_id in findings:
            self.db.add(row)
            self.db.flush()
            self.db.add(FindingEvidence(finding_id=row.id, evidence_id=evidence_id))
        self.db.commit()
        if findings:
            self.progress(f"Recorded {len(findings)} findings.", agent="network")

    # --- interpretation ----------------------------------------------------------------------

    def _interpret(self, coverage: list[CoverageItem]) -> None:
        check = "Plain-language summary by a language model"
        components = self.db.scalars(
            select(Component).where(Component.audit_id == self.audit.id).order_by(Component.key)
        ).all()
        if not components:
            coverage.append(
                CoverageItem(check=check, performed=False, reason="Nothing to describe.")
            )
            return
        aliases = {f"c{i}": c for i, c in enumerate(components, 1)}
        by_id = {c.id: alias for alias, c in aliases.items()}
        edges = self.db.scalars(
            select(ComponentEdge).where(ComponentEdge.audit_id == self.audit.id)
        ).all()
        titles = self.db.scalars(
            select(FindingRecord.title).where(FindingRecord.audit_id == self.audit.id)
        ).all()
        task = Task(
            purpose="network.interpret",
            instructions=INTERPRETATION_INSTRUCTIONS,
            data={
                "components": [
                    {"id": a, "kind": c.kind, "name": c.name, "service": c.service}
                    for a, c in aliases.items()
                ],
                "connections": [
                    {"from": by_id[e.source_id], "to": by_id[e.target_id], "kind": e.kind}
                    for e in edges
                ],
                "findings": sorted(set(titles)),
            },
            schema=INTERPRETATION_SCHEMA,
        )
        budget = self.model_budget()
        try:
            result = self.gateway.complete(
                self.db,
                task,
                Interpretation,
                workspace_id=self.audit.workspace_id,
                audit_id=self.audit.id,
                agent_run_id=self.run.id,
                budget_usd=budget,
            )
        except ModelUnavailable:
            coverage.append(
                CoverageItem(
                    check=check, performed=False, reason="No language model is configured."
                )
            )
            return
        except (BudgetExhausted, ModelFailed) as exc:
            self.progress(f"No model summary: {exc}.", level="warn", agent="network")
            coverage.append(CoverageItem(check=check, performed=False, reason=f"{exc}."))
            return
        notes = {
            str(aliases[n.id].id): n.description.strip()[:300]
            for n in result.components
            if n.id in aliases and n.description.strip()
        }
        dropped = sum(1 for n in result.components if n.id not in aliases)
        self.run.interpretation = {
            "method": EvidenceMethod.MODEL_INFERENCE,
            "summary": result.summary.strip()[:1200],
            "components": notes,
            "dropped_unknown_ids": dropped,
        }
        coverage.append(CoverageItem(check=check, performed=True))
        self.progress("A language model wrote a summary of the map.", agent="network")


def _github_client(settings: Settings) -> Callable[[], httpx.Client]:
    return lambda: httpx.Client(
        base_url=settings.github_api_url,
        timeout=httpx.Timeout(30, read=60),
        headers={"Accept": "application/vnd.github+json", "User-Agent": "vibe-audit"},
    )


def _osv_client(settings: Settings) -> Callable[[], httpx.Client]:
    return lambda: httpx.Client(
        base_url=settings.osv_api_url,
        timeout=httpx.Timeout(20, read=60),
        headers={"User-Agent": "vibe-audit"},
    )


def run_job(db: Session, job: Job) -> None:
    settings = get_settings()
    Pipeline(
        db,
        UUID(job.payload["audit_id"]),
        settings=settings,
        store=get_object_store(),
        gateway=get_gateway(),
        github=_github_client(settings),
    ).run()


def fail_orphaned(db: Session) -> int:
    """Audits whose job failed for good (for example a worker that kept dying)."""
    dead = select(Job.payload["audit_id"].astext).where(Job.kind == JOB_KIND, Job.state == "failed")
    result = db.execute(
        update(Audit)
        .where(Audit.state.in_(ACTIVE_STATES), Audit.id.cast(String).in_(dead))
        .values(state="failed", error="The audit stopped unexpectedly.", finished_at=_now())
    )
    db.commit()
    return result.rowcount
