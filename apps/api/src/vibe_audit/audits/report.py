"""The audit report: one document built from stored results, never from a model's memory.

Every summary sentence cites findings, every finding cites evidence, every deduction and
reconciliation points at a finding; check() lists any reference that does not resolve. The PDF
is the same document printed by a browser that has no network access.
"""

import html
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vibe_audit.audits import scoring
from vibe_audit.audits.models import (
    AgentRun,
    Audit,
    EvidenceRecord,
    FindingEvidence,
    FindingReconciliation,
    FindingRecord,
    TestResultRecord,
)
from vibe_audit.audits.results import requirement_matrix

FORMAT = "vibe-audit-report/1"
AGENT_ORDER = ["security", "functional", "product", "network", "chief"]


def _utc(moment: datetime | None) -> str | None:
    """ISO 8601 in UTC: the database may hand back times in the server's own offset."""
    return moment.astimezone(UTC).isoformat() if moment else None


def _basis(methods: set[str]) -> str:
    if "model_inference" in methods:
        return "model_opinion"
    if methods & {"runtime_observation", "test_execution"}:
        return "measured"
    return "read_from_source"


def build(db: Session, audit: Audit, application_name: str) -> dict[str, Any]:
    findings = list(db.scalars(select(FindingRecord).where(FindingRecord.audit_id == audit.id)))
    evidence = {
        e.id: e
        for e in db.scalars(select(EvidenceRecord).where(EvidenceRecord.audit_id == audit.id))
    }
    links: dict[Any, list] = {}
    for finding_id, evidence_id in db.execute(
        select(FindingEvidence.finding_id, FindingEvidence.evidence_id).where(
            FindingEvidence.finding_id.in_([f.id for f in findings])
        )
    ):
        links.setdefault(finding_id, []).append(evidence_id)
    reconciled = {
        r.finding_id: r
        for r in db.scalars(
            select(FindingReconciliation).where(FindingReconciliation.audit_id == audit.id)
        )
    }
    runs = list(db.scalars(select(AgentRun).where(AgentRun.audit_id == audit.id)))
    chief = next((r for r in runs if r.agent == "chief"), None)
    tests = list(db.scalars(select(TestResultRecord).where(TestResultRecord.audit_id == audit.id)))

    scored = {
        f.id: scoring.Scored(f.id, f.agent, f.rule, f.severity, f.verification, f.confidence)
        for f in findings
    }
    ordered = sorted(findings, key=lambda f: scoring.order_key(scored[f.id]))
    cited: set = set()
    items = []
    for f in ordered:
        ids = sorted(links.get(f.id, []), key=str)
        cited.update(ids)
        r = reconciled.get(f.id)
        if r:
            cited.update(r.evidence_ids)
        items.append(
            {
                "id": str(f.id),
                "agent": f.agent,
                "rule": f.rule,
                "title": f.title,
                "severity": f.severity,
                "verification": f.verification,
                "confidence": f.confidence,
                "basis": _basis({evidence[i].method for i in ids if i in evidence}),
                "subject": f.subject,
                "description": f.description,
                "impact": f.impact,
                "recommendation": f.recommendation,
                "priority": scoring.priority(scored[f.id]),
                "evidence_ids": [str(i) for i in ids],
                "reconciliation": (
                    {
                        "relation": r.relation,
                        "previous": r.previous,
                        "note": r.note,
                        "related_finding_id": (
                            str(r.related_finding_id) if r.related_finding_id else None
                        ),
                        "evidence_ids": list(r.evidence_ids),
                    }
                    if r
                    else None
                ),
            }
        )
    scores = audit.scores or {}
    return {
        "format": FORMAT,
        "generated_at": datetime.now(UTC).isoformat(),
        "audit": {
            "id": str(audit.id),
            "application_id": str(audit.application_id),
            "application_name": application_name,
            "state": audit.state,
            "created_at": _utc(audit.created_at),
            "finished_at": _utc(audit.finished_at),
            "config_version": audit.config_version,
            "sources": [
                {
                    k: v
                    for k, v in s.items()
                    if k in ("kind", "label", "commit_sha", "sha256", "host")
                }
                for s in audit.snapshot
            ],
        },
        "rules_version": scores.get("rules_version"),
        "readiness": scores.get("readiness"),
        "dimensions": scores.get("dimensions", []),
        "summary": (chief.interpretation or {}).get("claims", []) if chief else [],
        "findings": items,
        "evidence": {
            str(i): {
                "method": e.method,
                "tool": e.tool,
                "tool_version": e.tool_version,
                "summary": e.summary,
                "locations": e.locations,
                "sha256": e.sha256,
                "captured_at": _utc(e.captured_at),
            }
            for i, e in sorted(evidence.items(), key=lambda kv: str(kv[0]))
            if i in cited or str(i) in cited
        },
        "requirements": [
            {"text": r.text, "kind": r.kind, "status": r.status, "reason": r.reason}
            for r in requirement_matrix((audit.inputs or {}).get("requirements", []), tests)
        ],
        "coverage": [
            {"agent": r.agent, "state": r.state, "items": r.coverage}
            for r in sorted(
                runs, key=lambda r: AGENT_ORDER.index(r.agent) if r.agent in AGENT_ORDER else 99
            )
        ],
    }


def check(report: dict[str, Any]) -> list[str]:
    """Every reference in the report, and what does not resolve. Empty means grounded."""
    problems = []
    findings = {f["id"]: f for f in report["findings"]}
    evidence = report["evidence"]
    for f in report["findings"]:
        if not f["evidence_ids"]:
            problems.append(f"finding {f['id']} cites no evidence")
        problems += [
            f"finding {f['id']} cites missing evidence {e}"
            for e in f["evidence_ids"]
            if e not in evidence
        ]
        r = f["reconciliation"]
        if r:
            problems += [
                f"reconciliation of {f['id']} cites missing evidence {e}"
                for e in r["evidence_ids"]
                if e not in evidence
            ]
            if r["related_finding_id"] and r["related_finding_id"] not in findings:
                problems.append(f"reconciliation of {f['id']} cites a missing finding")
    for claim in report["summary"]:
        if not claim["finding_ids"]:
            problems.append(f"summary sentence cites nothing: {claim['text'][:60]}")
        problems += [
            f"summary sentence cites missing finding {i}"
            for i in claim["finding_ids"]
            if i not in findings
        ]
    for d in report["dimensions"]:
        for deduction in d.get("deductions", []):
            target = findings.get(deduction["finding_id"])
            if target is None:
                problems.append(f"{d['dimension']} deduction cites missing finding")
            elif target["verification"] != "verified":
                problems.append(f"{d['dimension']} deduction rests on an unconfirmed finding")
    return problems


# --- printing ----------------------------------------------------------------------------

LABEL = {
    "verified": "Confirmed",
    "hypothesis": "Unconfirmed",
    "disputed": "Disputed",
    "refuted": "Ruled out",
    "measured": "Measured",
    "read_from_source": "Read from source",
    "model_opinion": "Model opinion",
}

CSS = """
body { font: 10.5pt/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; color: #111;
       margin: 0; }
h1 { font-size: 20pt; margin: 0 0 4pt; } h2 { font-size: 13pt; margin: 18pt 0 6pt;
  border-bottom: 1px solid #ccc; padding-bottom: 3pt; } h3 { font-size: 11pt; margin: 0 0 3pt; }
.muted { color: #555; } .big { font-size: 28pt; font-weight: 700; }
table { border-collapse: collapse; width: 100%; } th, td { text-align: left; padding: 3pt 6pt 3pt 0;
  border-bottom: 1px solid #e5e5e5; vertical-align: top; } th { font-weight: 600; }
.finding { border: 1px solid #ddd; border-radius: 4pt; padding: 6pt 8pt; margin: 6pt 0;
  break-inside: avoid; }
.tag { display: inline-block; border: 1px solid #999; border-radius: 3pt; padding: 0 4pt;
  font-size: 8.5pt; margin-right: 3pt; }
.opinion { border-style: dashed; } code { font-size: 8.5pt; word-break: break-all; }
"""


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:g}"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def to_html(report: dict[str, Any]) -> str:
    a, ready = report["audit"], report["readiness"] or {}
    aliases = {f["id"]: f"F{i}" for i, f in enumerate(report["findings"], 1)}
    parts = [
        f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Audit of "
        f"{_e(a['application_name'])}</title><style>{CSS}</style></head><body>",
        f"<h1>Audit of {_e(a['application_name'])}</h1>",
        f"<p class='muted'>Audit {_e(a['id'])}, "
        f"started {_e(a['created_at'][:16].replace('T', ' '))} UTC. "
        f"Rules version {_e(report['rules_version'])}, "
        f"configuration {_e(a['config_version'])}.</p>",
        "<h2>Readiness</h2>",
    ]
    if ready.get("value") is not None:
        parts.append(
            f"<p><span class='big'>{ready['value']:g}</span> / 100"
            + (" <span class='tag'>Provisional</span>" if ready.get("provisional") else "")
            + "</p>"
        )
    else:
        parts.append("<p><strong>Not scored.</strong></p>")
    for line in [ready.get("withheld_reason"), *ready.get("caps", [])]:
        if line:
            parts.append(f"<p class='muted'>{_e(line)}</p>")
    parts.append(
        "<table><tr><th>Dimension</th><th>Score</th><th>Coverage</th><th>Note</th></tr>"
        + "".join(
            f"<tr><td>{_e(d['dimension'].title())}</td>"
            f"<td>{_number(d['value'])}</td>"
            f"<td>{round(d['coverage'] * 100)}%</td>"
            f"<td>{_e(d.get('withheld_reason') or '')}</td></tr>"
            for d in report["dimensions"]
        )
        + "</table>"
    )
    if report["summary"]:
        parts.append(
            "<h2>Summary</h2><p class='muted'>Written by a language model from the "
            "findings below. Each sentence names the findings it rests on.</p><ul>"
        )
        parts += [
            f"<li>{_e(c['text'])} <span class='muted'>"
            f"({', '.join(aliases.get(i, '?') for i in c['finding_ids'])})</span></li>"
            for c in report["summary"]
        ]
        parts.append("</ul>")
    parts.append(f"<h2>Findings ({len(report['findings'])})</h2>")
    parts.append(
        "<p class='muted'>Confirmed critical findings first, then by priority = impact &times; "
        "likelihood &times; confidence &divide; effort.</p>"
    )
    for f in report["findings"]:
        p, r = f["priority"], f["reconciliation"]
        opinion = " opinion" if f["basis"] == "model_opinion" else ""
        parts.append(
            f"<div class='finding'><h3>{aliases[f['id']]}. {_e(f['title'])}</h3>"
            f"<span class='tag'>{_e(f['agent'])}</span><span class='tag'>{_e(f['severity'])}</span>"
            f"<span class='tag'>{_e(LABEL[f['verification']])}</span>"
            f"<span class='tag{opinion}'>{_e(LABEL[f['basis']])}</span>"
            f"<span class='muted'> priority {p['value']} = {p['impact']} &times; "
            f"{p['likelihood']} &times; {p['confidence']} &divide; {p['effort']} effort</span>"
            + (f"<p><code>{_e(f['subject'])}</code></p>" if f["subject"] else "")
            + f"<p>{_e(f['description'])}</p><p><strong>What to do:</strong> "
            f"{_e(f['recommendation'])}</p>"
            + (
                f"<p><strong>Reconciliation ({_e(r['relation'])}, was "
                f"{_e(LABEL[r['previous']].lower())}):</strong> {_e(r['note'])}</p>"
                if r
                else ""
            )
            + "<p class='muted'>Evidence: "
            + "; ".join(
                f"{_e(report['evidence'][e]['tool'])}: {_e(report['evidence'][e]['summary'][:200])}"
                for e in f["evidence_ids"]
                if e in report["evidence"]
            )
            + "</p></div>"
        )
    if report["requirements"]:
        parts.append("<h2>Requirements</h2><table><tr><th>Requirement</th><th>Result</th></tr>")
        parts += [
            f"<tr><td>{_e(r['text'])}</td><td>{_e(r['status'].replace('_', ' '))}"
            + (f"<br><span class='muted'>{_e(r['reason'])}</span>" if r["reason"] else "")
            + "</td></tr>"
            for r in report["requirements"]
        ]
        parts.append("</table>")
    parts.append("<h2>Coverage</h2>")
    for run in report["coverage"]:
        parts.append(f"<h3>{_e(run['agent'].title())} ({_e(run['state'])})</h3><ul>")
        parts += [
            f"<li>{'Checked' if c['performed'] else 'Not checked'}: {_e(c['check'])}"
            + (f" <span class='muted'>({_e(c['reason'])})</span>" if c.get("reason") else "")
            + "</li>"
            for c in run["items"]
        ]
        parts.append("</ul>")
    parts.append("</body></html>")
    return "".join(parts)


class PdfUnavailable(Exception):
    pass


def to_pdf(document: str, channel: str | None = None) -> bytes:
    """Print the report with a browser that cannot reach the network."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            if channel:
                browser = pw.chromium.launch(channel=channel)
            else:
                try:
                    browser = pw.chromium.launch()
                except PlaywrightError as exc:
                    if "Executable doesn't exist" not in str(exc):
                        raise
                    browser = pw.chromium.launch(channel="chrome")
        except PlaywrightError as exc:
            raise PdfUnavailable("No browser is available to print the report.") from exc
        try:
            context = browser.new_context(offline=True, java_script_enabled=False)
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content(document, wait_until="load")
            return page.pdf(
                format="A4",
                margin={"top": "16mm", "bottom": "16mm", "left": "14mm", "right": "14mm"},
                print_background=True,
            )
        finally:
            browser.close()
