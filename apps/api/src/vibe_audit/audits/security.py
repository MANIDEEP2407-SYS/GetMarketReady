"""The Security agent: static rules, dependency advisories and passive checks of verified hosts.

Every finding comes from a deterministic tool with fixed wording (analysis.security_rules). No
model decides whether something is a vulnerability.
"""

import hashlib
from collections import defaultdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import select

from vibe_audit.analysis import dependencies, probes, sast
from vibe_audit.analysis.security_rules import SECURITY_RULES
from vibe_audit.applications.models import HostVerification, TestAuthorization
from vibe_audit.audits.models import FindingEvidence, FindingRecord
from vibe_audit.contracts import (
    AgentId,
    AgentResult,
    CoverageItem,
    EvidenceMethod,
    Finding,
    Observation,
    Severity,
)

if TYPE_CHECKING:
    from vibe_audit.audits.pipeline import Pipeline

MAX_LOCATIONS = 10
AGENT = AgentId.SECURITY


class SecurityAgent:
    def __init__(self, pipeline: "Pipeline"):
        self.p = pipeline
        self.evidence: list = []
        self.findings: list[tuple[FindingRecord, Finding, object]] = []
        self.coverage: list[CoverageItem] = []

    # --- helpers -------------------------------------------------------------------------

    def _finding(
        self,
        rule_id: str,
        *,
        key: str,
        evidence,
        component: str,
        description_extra: str = "",
        severity: Severity | None = None,
        title: str | None = None,
        impact: str | None = None,
        recommendation: str | None = None,
        runtime: bool = False,
    ) -> None:
        rule = SECURITY_RULES[rule_id]
        record, _ = evidence
        self.evidence.append(evidence)
        description = (rule.description + " " + description_extra).strip()
        finding = Finding(
            id=uuid4(),
            agent=AGENT,
            rule=rule.id,
            title=title or rule.title,
            description=description,
            severity=severity or rule.severity,
            verification=rule.verification,
            confidence=rule.confidence,
            observation=Observation.RUNTIME if runtime else Observation.STATIC,
            component=component,
            impact=impact or rule.impact,
            recommendation=recommendation or rule.recommendation,
            evidence_ids=[record.id],
        )
        row = FindingRecord(
            id=finding.id,
            workspace_id=self.p.audit.workspace_id,
            audit_id=self.p.audit.id,
            agent_run_id=self.run.id,
            agent=AGENT,
            rule=rule.id,
            fingerprint=hashlib.sha256(f"{rule.id}|{key}".encode()).hexdigest(),
            title=finding.title,
            description=description,
            impact=finding.impact,
            recommendation=finding.recommendation,
            severity=finding.severity,
            verification=finding.verification,
            confidence=finding.confidence,
            observation=finding.observation,
            component_id=None,
            subject=component[:300],
        )
        self.findings.append((row, finding, record.id))

    # --- the run -------------------------------------------------------------------------

    def execute(self, code, snapshot: list[dict]) -> None:
        p = self.p
        self.run = p.start_run(AGENT)
        p.progress("Security agent started.", agent=AGENT)
        self._static(code)
        self._dependencies(code)
        p.checkpoint("testing")
        self._live(snapshot)
        self.coverage.append(
            CoverageItem(
                check="Running the submitted code in a sandbox and testing it dynamically",
                performed=False,
                reason="The sandbox runner needs container isolation, which this installation "
                "does not have. Submitted code is only read as text.",
            )
        )
        self.coverage.append(
            CoverageItem(
                check="Active attacks (injection payloads, authentication bypass, fuzzing)",
                performed=False,
                reason="Not part of this version. Live checks are passive and read-only.",
            )
        )
        AgentResult(
            task_id=self.run.id,
            agent=AGENT,
            evidence=[c for _, c in self.evidence],
            findings=[f for _, f, _ in self.findings],
            coverage=self.coverage,
        )
        p.db.add_all([r for r, _ in self.evidence])
        p.db.flush()
        for row, _, evidence_id in self.findings:
            p.db.add(row)
            p.db.flush()
            p.db.add(FindingEvidence(finding_id=row.id, evidence_id=evidence_id))
        self.run.coverage = [c.model_dump() for c in self.coverage]
        self.run.state, self.run.finished_at = "complete", datetime.now(UTC)
        p.db.commit()
        counts = defaultdict(int)
        for _, finding, _ in self.findings:
            counts[finding.severity] += 1
        summary = ", ".join(f"{n} {s}" for s, n in counts.items()) or "none"
        p.progress(f"Security agent finished. Findings: {summary}.", agent=AGENT)

    # --- static --------------------------------------------------------------------------

    def _static(self, code) -> None:
        hits: list[sast.Hit] = []
        for label, files, _profile, stats in code:
            hits += sast.scan(label, files)
            hits += sast.credential_file_hits(label, stats.secret_files)
        grouped: dict[tuple[str, str, str], list[sast.Hit]] = defaultdict(list)
        for hit in hits:
            grouped[(hit.rule, hit.source, hit.path)].append(hit)
        for (rule_id, source, path), group in grouped.items():
            rule = SECURITY_RULES[rule_id]
            locations = [
                {"source": h.source, "path": h.path, "line": h.line, "excerpt": h.excerpt}
                for h in group[:MAX_LOCATIONS]
            ]
            more = len(group) - len(locations)
            summary = f"{rule.title}: {path}:{group[0].line}" + (
                f" and {len(group) - 1} more lines" if len(group) > 1 else ""
            )
            evidence = self.p.evidence(
                sast.TOOL,
                summary,
                locations,
                run=self.run,
                tool_version=sast.TOOL_VERSION,
            )
            extra = f"{len(group)} places in this file." if len(group) > 1 else ""
            if more:
                extra += f" The first {len(locations)} are listed."
            self._finding(
                rule_id,
                key=f"{source}|{path}",
                evidence=evidence,
                component=path,
                description_extra=extra,
            )
        have_code = bool(code)
        reason = None if have_code else "No readable source code was submitted."
        for check in (
            "Credentials and keys written in source code",
            "Credential files committed with the source",
            "Code patterns: SQL and shell commands built from variables, dynamic evaluation, "
            "unescaped HTML, disabled TLS and token checks, debug mode, fast password hashes "
            "(JavaScript, TypeScript and Python)",
        ):
            self.coverage.append(CoverageItem(check=check, performed=have_code, reason=reason))
        self.coverage.append(
            CoverageItem(
                check="Data-flow tracing from user input to dangerous calls",
                performed=False,
                reason="The rules read single lines; pattern findings stay hypotheses until "
                "confirmed.",
            )
        )
        self.p.progress(
            f"Static security rules: {len(hits)} matches in "
            f"{len({(h.source, h.path) for h in hits})} files.",
            agent=AGENT,
        )

    # --- dependencies --------------------------------------------------------------------

    def _dependencies(self, code) -> None:
        packages: list[dependencies.Package] = []
        unpinned: dict[str, int] = {}
        lockfiles: list[str] = []
        unreadable: list[str] = []
        for label, files, _profile, _stats in code:
            manifests = dependencies.collect(label, files)
            packages += manifests.packages
            unpinned |= {f"{label}/{k}": v for k, v in manifests.unpinned.items()}
            lockfiles += manifests.lockfiles
            unreadable += manifests.unreadable
        check = "Known vulnerabilities in exactly pinned dependencies (OSV database)"
        if not packages:
            self.coverage.append(
                CoverageItem(
                    check=check,
                    performed=False,
                    reason="No lockfile or exact version pins were found.",
                )
            )
        else:
            try:
                with self.p.osv() as client:
                    advisories, truncated = dependencies.lookup(
                        client, packages, max_advisories=self.p.settings.osv_max_advisories
                    )
            except dependencies.OsvUnavailable as exc:
                self.coverage.append(
                    CoverageItem(
                        check=check, performed=False, reason=f"OSV could not be reached ({exc})."
                    )
                )
                self.p.progress(
                    "The vulnerability database could not be reached.", level="warn", agent=AGENT
                )
                advisories, truncated = {}, False
            else:
                self.coverage.append(CoverageItem(check=check, performed=True))
                if truncated:
                    self.coverage.append(
                        CoverageItem(
                            check="Details of every advisory",
                            performed=False,
                            reason=f"Only the first {self.p.settings.osv_max_advisories} "
                            "advisories were fetched.",
                        )
                    )
            for index, found in advisories.items():
                package = packages[index]
                self._vulnerable(package, found)
            self.p.progress(
                f"Checked {len(packages)} pinned dependencies from {len(lockfiles)} files; "
                f"{len(advisories)} have published advisories.",
                agent=AGENT,
            )
        for path, count in unpinned.items():
            self.coverage.append(
                CoverageItem(
                    check=f"Dependencies in {path}",
                    performed=False,
                    reason=f"{count} entries are version ranges with no lockfile beside them; "
                    "the installed versions cannot be known.",
                )
            )
        for path in unreadable:
            self.coverage.append(
                CoverageItem(
                    check=f"Dependencies in {path}",
                    performed=False,
                    reason="The file could not be parsed.",
                )
            )

    def _vulnerable(
        self, package: dependencies.Package, found: list[dependencies.Advisory]
    ) -> None:
        ids = [a.id for a in found]
        names = ", ".join(ids[:6]) + (f" and {len(ids) - 6} more" if len(ids) > 6 else "")
        fix, unfixed = dependencies.upgrade_target(package.version, found)
        severity = dependencies.worst(found, dev=package.dev)
        summary = (
            f"{package.name} {package.version} ({package.ecosystem}) is listed as affected by "
            f"{names}. Pinned at {package.path}:{package.line}."
        )
        evidence = self.p.evidence(
            dependencies.TOOL,
            summary,
            [
                {
                    "source": package.source,
                    "path": package.path,
                    "line": package.line,
                    "excerpt": f"{package.name}@{package.version}",
                },
            ],
            run=self.run,
            tool_version=dependencies.TOOL_VERSION,
        )
        extra = "Advisories: " + "; ".join(f"{a.id}: {a.summary}" for a in found[:5]) + "."
        if package.dev:
            extra += " Used for development only, so severity is one level lower."
        if any(not a.severity_known for a in found):
            extra += " At least one advisory has no severity label; it was counted as medium."
        if fix:
            recommendation = f"Upgrade {package.name} to {fix} or later, then run the tests."
            if unfixed:
                recommendation += " At least one advisory lists no fixed version yet."
        else:
            recommendation = (
                f"No fixed version is listed for {package.name}; consider replacing it."
            )
        self._finding(
            "SEC-VULNERABLE-DEPENDENCY",
            key=f"{package.ecosystem}|{package.name.lower()}|{package.version}",
            evidence=evidence,
            component=f"{package.name}@{package.version}",
            description_extra=extra,
            severity=severity,
            title=f"Vulnerable dependency: {package.name} {package.version}",
            impact="See the advisories: " + ", ".join(a.url for a in found[:3]),
            recommendation=recommendation,
        )

    # --- live hosts ----------------------------------------------------------------------

    def _live(self, snapshot: list[dict]) -> None:
        p = self.p
        urls = [e for e in snapshot if e["kind"] == "url" and e.get("host")]
        if not urls:
            self.coverage.append(
                CoverageItem(
                    check="Passive checks of the live site",
                    performed=False,
                    reason="No URL was submitted.",
                )
            )
            return
        now = datetime.now(UTC)
        for entry in urls:
            host, check = entry["host"], f"Passive checks of {entry['host']}"
            authorized = p.db.scalar(
                select(TestAuthorization.id).where(
                    TestAuthorization.application_id == p.audit.application_id,
                    TestAuthorization.target_host == host,
                    TestAuthorization.revoked_at.is_(None),
                    TestAuthorization.expires_at > now,
                )
            )
            if not authorized:
                self.coverage.append(
                    CoverageItem(
                        check=check,
                        performed=False,
                        reason="Testing of this host is not authorized, or consent ended.",
                    )
                )
                continue
            verification = p.db.scalar(
                select(HostVerification).where(
                    HostVerification.application_id == p.audit.application_id,
                    HostVerification.host == host,
                )
            )
            if not verification:
                self.coverage.append(
                    CoverageItem(
                        check=check,
                        performed=False,
                        reason="Control of this host has not been proven.",
                    )
                )
                continue
            allow_loopback = p.settings.probe_allow_loopback
            base = probes.target_base(entry["locator"], allow_loopback=allow_loopback)
            with p.probers({host}) as prober:
                problem = probes.check_token(prober, base, verification.token)
                if problem:
                    self.coverage.append(
                        CoverageItem(
                            check=check,
                            performed=False,
                            reason=f"Proof of control failed at audit time: {problem}.",
                        )
                    )
                    p.progress(
                        f"Skipped {host}: proof of control failed ({problem}).",
                        level="warn",
                        agent=AGENT,
                    )
                    continue
                p.progress(
                    f"Proof of control confirmed for {host}; running passive checks.", agent=AGENT
                )
                result = probes.run(prober, base, allow_loopback=allow_loopback)
            for done in result.performed:
                self.coverage.append(CoverageItem(check=f"{host}: {done}", performed=True))
            for skipped, reason in result.skipped.items():
                self.coverage.append(
                    CoverageItem(check=f"{host}: {skipped}", performed=False, reason=reason)
                )
            for refused in result.refused:
                self.coverage.append(
                    CoverageItem(
                        check=f"Request to {refused.split(':')[0]}",
                        performed=False,
                        reason=f"Refused: {refused}",
                    )
                )
            for seen in result.observed:
                evidence = p.evidence(
                    probes.TOOL,
                    f"{seen.url}: {seen.summary}",
                    [{"source": host, "path": seen.url, "line": 0, "excerpt": seen.summary}],
                    run=self.run,
                    tool_version=probes.TOOL_VERSION,
                    method=EvidenceMethod.RUNTIME_OBSERVATION,
                )
                self._finding(
                    seen.rule,
                    key=f"{host}|{seen.rule}|{seen.summary}",
                    evidence=evidence,
                    component=host,
                    runtime=True,
                    description_extra=f"Observed: {seen.summary}",
                )
            p.progress(
                f"Passive checks of {host}: {result.requests} requests, "
                f"{len(result.observed)} observations.",
                agent=AGENT,
            )
