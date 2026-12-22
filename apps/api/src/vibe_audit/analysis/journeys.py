"""Journey scripts: a small, line-based language for checking one user flow in a browser.

    # Sign in with the test account
    go to /login
    fill "Email" with "tester@example.com"
    click "Sign in"
    expect text "Welcome back"
    expect url contains "/dashboard"

A script parses into Steps, which the browser runner executes one by one. Parsing is strict:
an unknown line is an error with its line number, never a guess. Steps that type, click or
press keys may change data, so a script with any of them is marked as writing, and writing
journeys never run against an application marked as production.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

MAX_STEPS = 40
MAX_VALUE = 500

Action = Literal[
    "goto",
    "click",
    "fill",
    "select",
    "check",
    "press",
    "expect_text",
    "expect_no_text",
    "expect_url",
    "expect_title",
]
READ_ONLY: set[str] = {"goto", "expect_text", "expect_no_text", "expect_url", "expect_title"}
ROLES = ("button", "link", "checkbox", "tab", "menuitem")

_Q = r'"((?:[^"\\]|\\.)*)"'  # a double-quoted string; \" escapes a quote
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("goto", re.compile(r"^(?:go to|open)\s+(\S+)$", re.I)),
    ("click", re.compile(rf"^click(?:\s+({'|'.join(ROLES)}))?\s+{_Q}$", re.I)),
    ("fill", re.compile(rf"^fill\s+{_Q}\s+with\s+{_Q}$", re.I)),
    ("select", re.compile(rf"^select\s+{_Q}\s+in\s+{_Q}$", re.I)),
    ("check", re.compile(rf"^check\s+{_Q}$", re.I)),
    ("press", re.compile(rf"^press\s+{_Q}$", re.I)),
    ("expect_no_text", re.compile(rf"^expect\s+no\s+text\s+{_Q}$", re.I)),
    ("expect_text", re.compile(rf"^expect\s+text\s+{_Q}$", re.I)),
    ("expect_url", re.compile(rf"^expect\s+url\s+contains\s+{_Q}$", re.I)),
    ("expect_title", re.compile(rf"^expect\s+title\s+contains\s+{_Q}$", re.I)),
]
_KEYS = re.compile(
    r"^(?:(?:Control|Shift|Alt|Meta)\+)*(?:[A-Za-z0-9]|Enter|Tab|Escape|Backspace|"
    r"Delete|Space|Arrow(?:Up|Down|Left|Right)|Home|End|PageUp|PageDown)$"
)


@dataclass(frozen=True)
class Step:
    action: Action
    line: int
    text: str  # the line as written, for reports
    target: str = ""  # a path, an accessible name, a label or the expected text
    value: str = ""  # what to type or select
    role: str = ""  # optional role for click

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v != ""}


@dataclass
class Parsed:
    steps: list[Step] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def writes(self) -> bool:
        return writes(self.steps)


def writes(steps: list[Step]) -> bool:
    """Whether a journey may change data: anything but navigation, link clicks and checks."""
    return any(
        s.action not in READ_ONLY and not (s.action == "click" and s.role == "link") for s in steps
    )


def _unquote(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def parse(script: str) -> Parsed:
    result = Parsed()
    for number, raw in enumerate(script.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        for action, pattern in _PATTERNS:
            if match := pattern.match(line):
                step = _build(action, match, number, line)
                if isinstance(step, str):
                    result.errors.append(f"Line {number}: {step}")
                else:
                    result.steps.append(step)
                break
        else:
            result.errors.append(f"Line {number}: not understood: {line[:80]}")
    if not result.steps and not result.errors:
        result.errors.append("The journey has no steps.")
    elif result.steps and result.steps[0].action != "goto":
        result.errors.append("The first step must be 'go to <path>'.")
    if len(result.steps) > MAX_STEPS:
        result.errors.append(f"At most {MAX_STEPS} steps.")
    return result


def _build(action: str, match: re.Match[str], number: int, line: str) -> Step | str:
    groups = [g for g in match.groups()]
    if action == "goto":
        target = groups[0]
        if not (target.startswith("/") or re.match(r"^https?://", target, re.I)):
            return "a path must start with / (or be a full http(s) URL on the tested host)"
        return Step("goto", number, line, target=target)
    if action == "click":
        role, name = groups
        return Step("click", number, line, target=_unquote(name), role=(role or "").lower())
    if action in ("fill", "select"):
        first, second = (_unquote(g) for g in groups)
        if len(first) > MAX_VALUE or len(second) > MAX_VALUE:
            return f"values are limited to {MAX_VALUE} characters"
        # fill "<label>" with "<value>"; select "<option>" in "<label>"
        if action == "fill":
            return Step("fill", number, line, target=first, value=second)
        return Step("select", number, line, target=second, value=first)
    if action == "press":
        key = _unquote(groups[0])
        if not _KEYS.match(key):
            return f"unknown key {key!r}; use names such as Enter, Tab or Control+a"
        return Step("press", number, line, target=key)
    text = _unquote(groups[0])
    if not text:
        return "the quoted text is empty"
    if len(text) > MAX_VALUE:
        return f"values are limited to {MAX_VALUE} characters"
    return Step(action, number, line, target=text)  # type: ignore[arg-type]


def from_dicts(items: list[dict]) -> list[Step]:
    return [Step(**{"target": "", "value": "", "role": "", **item}) for item in items]
