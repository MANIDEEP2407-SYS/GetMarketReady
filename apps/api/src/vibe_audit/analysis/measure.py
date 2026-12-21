"""Measures a page in the journey runner's browser: accessibility rules, timing and mobile layout.

Everything here is a measurement of one page load from the audit worker, in a fresh context
behind the same egress proxy as journeys. It only loads pages (GET), so it is safe on
production. Accessibility uses axe-core (vendored, MPL-2.0, see vendor/axe-core/LICENSE);
automated rules cover only part of WCAG, so a clean result is not a conformance claim.
"""

import contextlib
import hashlib
import json
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError

from vibe_audit.analysis.browser import UNREACHABLE, Runner, StepBlocked, _short

TOOL = "vibe-audit/page-measure"
AXE = Path(__file__).parent / "vendor" / "axe-core" / "axe.min.js"
AXE_VERSION = "4.14.1"
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
MAX_NODES = 5

DESKTOP = {"viewport": {"width": 1280, "height": 800}}
MOBILE = {
    "viewport": {"width": 375, "height": 812},
    "is_mobile": True,
    "has_touch": True,
    "device_scale_factor": 2,
}

# Navigation timing, Largest Contentful Paint and layout shifts, read from buffered entries.
TIMING = """async () => {
  const nav = performance.getEntriesByType('navigation')[0];
  const seen = {lcp: null, cls: 0};
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) seen.lcp = e.startTime;
    }).observe({type: 'largest-contentful-paint', buffered: true});
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) if (!e.hadRecentInput) seen.cls += e.value;
    }).observe({type: 'layout-shift', buffered: true});
  } catch (e) {}
  // The first paint can come after the load event: wait for it (at most 3 s), then a moment
  // more for a larger element to be reported.
  for (let waited = 0; seen.lcp === null && waited < 3000; waited += 50) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  await new Promise((resolve) => setTimeout(resolve, 150));
  const resources = performance.getEntriesByType('resource');
  const round = (v) => (v === null || v === undefined ? null : Math.round(v));
  return {
    ttfb_ms: nav ? round(nav.responseStart - nav.startTime) : null,
    dom_ready_ms: nav ? round(nav.domContentLoadedEventEnd - nav.startTime) : null,
    load_ms: nav ? round(Math.max(nav.loadEventEnd, nav.loadEventStart) - nav.startTime) : null,
    lcp_ms: round(seen.lcp),
    cls: Math.round(seen.cls * 1000) / 1000,
    requests: resources.length + 1,
    bytes: resources.reduce((sum, r) => sum + (r.transferSize || 0), nav ? nav.transferSize : 0),
  };
}"""

LAYOUT = """() => ({
  overflow_px: Math.max(0, document.documentElement.scrollWidth
                            - document.documentElement.clientWidth),
  viewport_meta: !!document.querySelector('meta[name="viewport"]'),
})"""

# What a reviewer would see at a glance: used for the heuristic review, never as a measurement.
OUTLINE = """() => {
  const clean = (s) => (s || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
  const name = (el) => clean(el.innerText || el.getAttribute('aria-label') || el.value
                             || el.getAttribute('title'));
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const all = (selector) => [...document.querySelectorAll(selector)].filter(visible);
  const label = (f) => clean((f.labels && f.labels[0] && f.labels[0].innerText)
      || f.getAttribute('aria-label') || f.placeholder || f.name || f.type);
  return {
    title: clean(document.title),
    lang: document.documentElement.lang || null,
    headings: all('h1, h2, h3').slice(0, 20).map((h) => h.tagName.toLowerCase() + ': ' + name(h)),
    actions: all('button, a[href], [role="button"], input[type="submit"]')
      .slice(0, 40).map(name).filter(Boolean),
    fields: all('input:not([type="hidden"]), select, textarea').slice(0, 30).map(label),
    words: ((document.body && document.body.innerText) || '').split(/\\s+/).filter(Boolean).length,
  };
}"""

RUN_AXE = """async (tags) => {
  const result = await Promise.race([
    axe.run(document, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']}),
    new Promise((_, reject) => setTimeout(() => reject(new Error('axe timed out')), 30000)),
  ]);
  return result.violations.map((v) => ({
    id: v.id, impact: v.impact, help: v.help, help_url: v.helpUrl,
    tags: v.tags.filter((t) => t.startsWith('wcag')), count: v.nodes.length,
    nodes: v.nodes.slice(0, MAX_NODES).map((n) => ({
      target: n.target.join(' '), html: n.html.slice(0, 200),
    })),
  }));
}""".replace("MAX_NODES", str(MAX_NODES))


@lru_cache
def _axe_source() -> str:
    return AXE.read_text(encoding="utf-8")


@dataclass
class PageMeasurement:
    url: str
    status: str = "measured"  # measured, blocked
    reason: str = ""
    http_status: int | None = None
    final_url: str = ""
    desktop: dict = field(default_factory=dict)
    mobile: dict = field(default_factory=dict)
    violations: list[dict] = field(default_factory=list)
    outline: dict = field(default_factory=dict)
    refused: list[str] = field(default_factory=list)
    screenshot: bytes | None = None
    mobile_screenshot: bytes | None = None
    ms: int = 0


def measure(runner: Runner, url: str) -> PageMeasurement:
    if (urlsplit(url).hostname or "").lower() != runner.host:
        raise StepBlocked(f"{url} is not on the tested host {runner.host}.")
    result = PageMeasurement(url)
    started = time.monotonic()
    requested: set[str] = set()
    for name, options in (("desktop", DESKTOP), ("mobile", MOBILE)):
        context = runner.new_context(**options)
        context.on("request", lambda r: requested.add((urlsplit(r.url).hostname or "").lower()))
        try:
            page = context.new_page()
            try:
                response = page.goto(url, wait_until="load")
            except PlaywrightError as exc:
                match = UNREACHABLE.search(str(exc))
                result.status = "blocked"
                result.reason = (
                    f"The page could not be loaded ({match[0]})." if match else _short(exc)
                )
                return result
            if response is not None and response.status >= 400:
                # An error page says nothing about the product's pages: report it, don't measure it.
                result.status, result.http_status = "blocked", response.status
                result.reason = f"The page returned HTTP {response.status}, so it was not measured."
                return result
            timing = page.evaluate(TIMING)
            layout = page.evaluate(LAYOUT)
            if name == "desktop":
                result.http_status = response.status if response else None
                result.final_url = page.url
                result.desktop = timing | layout
                result.outline = page.evaluate(OUTLINE)
                page.evaluate(_axe_source())
                result.violations = page.evaluate(RUN_AXE, WCAG_TAGS)
                with contextlib.suppress(PlaywrightError):
                    result.screenshot = page.screenshot(timeout=runner.step_timeout_ms)
            else:
                result.mobile = timing | layout
                with contextlib.suppress(PlaywrightError):
                    result.mobile_screenshot = page.screenshot(timeout=runner.step_timeout_ms)
        finally:
            context.close()
    refusals = {entry.split(":")[0]: entry for entry in runner.refused}
    result.refused = [refusals[h] for h in sorted(requested - {runner.host}) if h in refusals]
    result.ms = int((time.monotonic() - started) * 1000)
    return result


def summary(m: PageMeasurement) -> str:
    """One line for the evidence record; the full numbers are kept with the measurement."""
    d, mobile = m.desktop, m.mobile
    parts = [
        f"HTTP {m.http_status}",
        f"LCP {d.get('lcp_ms')} ms",
        f"CLS {d.get('cls')}",
        f"{d.get('requests')} requests",
        f"{len(m.violations)} accessibility rules failed",
        f"mobile overflow {mobile.get('overflow_px')} px",
    ]
    return f"{m.final_url or m.url}: " + ", ".join(parts)


def digest(m: PageMeasurement) -> str:
    body = json.dumps([m.desktop, m.mobile, m.violations], sort_keys=True).encode()
    return hashlib.sha256(body).hexdigest()
