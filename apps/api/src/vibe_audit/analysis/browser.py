"""Runs journeys in Chromium, behind the egress proxy, and keeps what happened as evidence.

One browser per tested host; one fresh context (no cookies, no storage) per journey. Every
step has a timeout, the whole journey has a time budget, and the first failing step ends it:
later steps are reported as skipped, never as passed. Each journey produces a Playwright
trace (open it at trace.playwright.dev or with `npx playwright show-trace`) and a screenshot
of where it ended.
"""

import contextlib
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, expect, sync_playwright

from vibe_audit.analysis.journeys import Step
from vibe_audit.net.egress_proxy import EgressProxy

TOOL = "vibe-audit/journey-runner"
MAX_TRACE_BYTES = 20 * 1024 * 1024
UNREACHABLE = re.compile(r"net::ERR_[A-Z_]+")


@dataclass
class StepResult:
    line: int
    text: str
    status: str  # passed, failed, skipped
    ms: int = 0
    error: str = ""


@dataclass
class JourneyRun:
    status: str  # passed, failed, blocked
    steps: list[StepResult]
    reason: str = ""  # why it failed or could not run
    final_url: str = ""
    page_errors: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)
    trace: bytes | None = None
    screenshot: bytes | None = None
    ms: int = 0

    @property
    def failed_step(self) -> StepResult | None:
        return next((s for s in self.steps if s.status == "failed"), None)


def _short(error: Exception) -> str:
    text = str(error).split("Call log:", 1)[0].strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " ".join(lines[:2])[:300] or type(error).__name__


class Runner:
    """with Runner('https://shop.example.com', ...) as runner: runner.run(steps)"""

    def __init__(
        self,
        base_url: str,
        *,
        allow_loopback: bool = False,
        channel: str | None = None,
        step_timeout_ms: int = 10_000,
        journey_seconds: int = 90,
    ):
        self.base_url = base_url
        self.host = (urlsplit(base_url).hostname or "").lower()
        self.allow_loopback, self.channel = allow_loopback, channel
        self.step_timeout_ms, self.journey_seconds = step_timeout_ms, journey_seconds
        self.version = ""

    def __enter__(self) -> "Runner":
        self._proxy = EgressProxy({self.host}, allow_loopback=self.allow_loopback).__enter__()
        self._pw = sync_playwright().start()
        try:
            self._browser = self._launch()
        except Exception:
            self._pw.stop()
            self._proxy.__exit__(None, None, None)
            raise
        self.version = self._browser.version
        return self

    def _launch(self):
        # "<-loopback>" removes Chromium's built-in proxy bypass for localhost.
        options = {
            "proxy": {"server": self._proxy.url, "bypass": "<-loopback>"},
            # The browser's own background traffic (updates, autofill, safe browsing) would only
            # be refused by the proxy and clutter the report.
            "args": [
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-domain-reliability",
                "--disable-features=AutofillServerCommunication,OptimizationHints,Translate,"
                "PasswordLeakDetection,SafeBrowsingEnhancedProtection",
                "--disable-client-side-phishing-detection",
                "--password-store=basic",
                "--no-pings",
            ],
        }
        if self.channel:
            return self._pw.chromium.launch(channel=self.channel, **options)
        try:
            return self._pw.chromium.launch(**options)
        except PlaywrightError as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            return self._pw.chromium.launch(channel="chrome", **options)

    def __exit__(self, *exc) -> None:
        try:
            self._browser.close()
        finally:
            self._pw.stop()
            self._proxy.__exit__(None, None, None)

    def new_context(self, **options):
        """A fresh context: no cookies or storage, service workers blocked, downloads refused."""
        context = self._browser.new_context(
            service_workers="block", accept_downloads=False, ignore_https_errors=False, **options
        )
        context.set_default_timeout(self.step_timeout_ms)
        context.set_default_navigation_timeout(self.step_timeout_ms)
        return context

    @property
    def refused(self) -> list[str]:
        return list(self._proxy.log.refused)

    def run(self, steps: list[Step]) -> JourneyRun:
        started = time.monotonic()
        context = self.new_context()
        context.tracing.start(screenshots=True, snapshots=True)
        # Only requests the page made are reported: the browser's own background traffic also goes
        # through the proxy (and is refused), but it says nothing about the application.
        requested: set[str] = set()
        context.on("request", lambda r: requested.add((urlsplit(r.url).hostname or "").lower()))
        page = context.new_page()
        page_errors: list[str] = []
        page.on(
            "pageerror",
            lambda e: len(page_errors) < 10 and page_errors.append(_short(e)),
        )
        results: list[StepResult] = []
        status, reason = "passed", ""
        for step in steps:
            if status != "passed":
                results.append(StepResult(step.line, step.text, "skipped"))
                continue
            if time.monotonic() - started > self.journey_seconds:
                status, reason = "failed", f"The journey took longer than {self.journey_seconds} s."
                results.append(StepResult(step.line, step.text, "failed", error=reason))
                continue
            began = time.monotonic()
            try:
                self._step(page, step)
            except StepBlocked as exc:
                status, reason = "blocked", str(exc)
                results.append(StepResult(step.line, step.text, "failed", error=reason))
            except (PlaywrightError, AssertionError, StepFailed) as exc:
                error = _short(exc)
                if step.action == "goto" and (match := UNREACHABLE.search(error)):
                    status, reason = "blocked", f"The page could not be loaded ({match[0]})."
                else:
                    status, reason = "failed", f"Line {step.line} ({step.text}): {error}"
                results.append(StepResult(step.line, step.text, "failed", error=error))
            else:
                ms = int((time.monotonic() - began) * 1000)
                results.append(StepResult(step.line, step.text, "passed", ms))
        run = JourneyRun(status, results, reason, page.url, page_errors)
        with contextlib.suppress(PlaywrightError):
            run.screenshot = page.screenshot(timeout=self.step_timeout_ms)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.zip"
            context.tracing.stop(path=path)
            if path.stat().st_size <= MAX_TRACE_BYTES:
                run.trace = path.read_bytes()
        context.close()
        refusals = {entry.split(":")[0]: entry for entry in self._proxy.log.refused}
        run.refused = [refusals[h] for h in sorted(requested - {self.host}) if h in refusals]
        run.ms = int((time.monotonic() - started) * 1000)
        return run

    def _step(self, page: Page, step: Step) -> None:
        if step.action == "goto":
            url = urljoin(self.base_url, step.target)
            if (urlsplit(url).hostname or "").lower() != self.host:
                raise StepBlocked(f"{step.target} is not on the tested host {self.host}.")
            response = page.goto(url, wait_until="load")
            if response is not None and response.status >= 400:
                raise StepFailed(f"the page returned HTTP {response.status}")
        elif step.action == "click":
            self._clickable(page, step).click()
        elif step.action == "fill":
            self._field(page, step.target).fill(step.value)
        elif step.action == "select":
            self._field(page, step.target).select_option(label=step.value)
        elif step.action == "check":
            self._field(page, step.target).check()
        elif step.action == "press":
            page.keyboard.press(step.target)
        else:
            self._expect(page, step)

    def _expect(self, page: Page, step: Step) -> None:
        timeout, seconds = self.step_timeout_ms, self.step_timeout_ms // 1000
        try:
            if step.action == "expect_text":
                expect(page.get_by_text(step.target).first).to_be_visible(timeout=timeout)
            elif step.action == "expect_no_text":
                expect(page.get_by_text(step.target)).to_have_count(0, timeout=timeout)
            elif step.action == "expect_url":
                expect(page).to_have_url(re.compile(re.escape(step.target)), timeout=timeout)
            elif step.action == "expect_title":
                expect(page).to_have_title(re.compile(re.escape(step.target)), timeout=timeout)
        except AssertionError:
            raise StepFailed(
                {
                    "expect_text": f'the text "{step.target}" did not appear within {seconds} s',
                    "expect_no_text": f'the text "{step.target}" was still shown after {seconds} s',
                    "expect_url": f'the address was {page.url}, not one containing "{step.target}"',
                    "expect_title": f'the title was "{page.title()}"',
                }[step.action]
            ) from None

    def _clickable(self, page: Page, step: Step):
        """By role and exact accessible name; without a role: button, then link, then text."""
        if step.role:
            return _single(page.get_by_role(step.role, name=step.target, exact=True), step)
        candidates = [
            page.get_by_role("button", name=step.target, exact=True),
            page.get_by_role("link", name=step.target, exact=True),
            page.get_by_text(step.target, exact=True),
        ]
        anything = candidates[0].or_(candidates[1]).or_(candidates[2])
        anything.first.wait_for(state="visible", timeout=self.step_timeout_ms)
        for locator in candidates:
            if locator.count():
                return _single(locator, step)
        raise StepFailed(f'nothing named "{step.target}" can be clicked')

    def _field(self, page: Page, label: str):
        field_ = page.get_by_label(label, exact=True).or_(
            page.get_by_placeholder(label, exact=True)
        )
        field_.first.wait_for(state="visible", timeout=self.step_timeout_ms)
        count = field_.count()
        if count > 1:
            raise StepFailed(f'{count} fields are labelled "{label}"')
        return field_


def _single(locator, step: Step):
    count = locator.count()
    if count > 1:
        raise StepFailed(f'{count} elements match "{step.target}"; name it more precisely')
    return locator


class StepFailed(Exception):
    """The application did not behave as the step expects."""


class StepBlocked(Exception):
    """The step could not be attempted, for a reason that is not the application's fault."""
