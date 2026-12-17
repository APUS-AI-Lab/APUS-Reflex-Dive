"""Identities and visible evidence for a single-window task."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from ..mac.capture import list_windows
from ..types import Candidate, Rect, WindowInfo
from .loop import PerceptionSnapshot
from .session import TaskStopped


def has_dialog_above(window: WindowInfo) -> bool:
    """Reject overlapping sheets, sibling windows and targets no longer on screen.

    Other apps above the target are fine for retained AXPress. Quartz has its
    own stricter foreground and hit-testing requirements.
    """
    b = window.bounds
    for live in list_windows(include_untitled=True, min_size=1):
        if live.window_id == window.window_id:
            return live.pid != window.pid or live.bounds != b or not live.on_screen
        if live.pid == window.pid and live.on_screen and intersects(live.bounds, b):
            return True
    return True


def intersects(a: Rect, b: Rect) -> bool:
    return a.right > b.x and a.bottom > b.y and b.right > a.x and b.bottom > a.y


def same_view(before: PerceptionSnapshot, after: PerceptionSnapshot) -> bool:
    a, b = before.frame, after.frame
    return a.window == b.window and a.bounds == b.bounds and a.image == b.image


def fresh_candidate(target: Candidate, fresh: PerceptionSnapshot) -> Candidate:
    matches = [
        c
        for c in fresh.candidates
        if (c.source, c.role, c.label, c.global_rect)
        == (target.source, target.role, target.label, target.global_rect)
    ]
    if len(matches) != 1 or matches[0].is_secure or (target.ax_ref is not None and matches[0].ax_ref is None):
        raise TaskStopped("Control changed, disappeared or is not unique", "blocked")
    c = matches[0]
    if not fresh.frame.bounds.contains(c.global_rect.cx, c.global_rect.cy):
        raise TaskStopped("Control is outside the selected window", "blocked")
    return c


_ACTIONS = {"Button", "Link"}
_OPEN = re.compile(r"preview|open|预览|查看|打开", re.I)
_TEXT = {"StaticText", "Text", "Label", "OCRText", "VisibleText"}
_MONTHS = {
    alias: n
    for n, word in enumerate(
        "january february march april may june july august september october november december".split(), 1
    )
    for alias in (word, word[:3])
}
_MONTHS["sept"] = 9
_CHINESE_MONTHS = "一 二 三 四 五 六 七 八 九 十 十一 十二".split()
_RESULT = re.compile(r"^\s*(?:preview\b|opened\b|viewing\b|已打开|正在查看|预览[：:\s·])", re.I)
_ID = re.compile(r"(?<![a-z0-9])[a-z](?:[a-z0-9]*(?:[-_][a-z0-9]+)+|[a-z]*\d{2,})(?![a-z0-9])")


def _role(c: Candidate) -> str:
    return c.role.removeprefix("AX")


def public_candidates(candidates: list[Candidate]) -> list[Candidate]:
    secure = [c.global_rect for c in candidates if c.is_secure or _role(c) == "SecureTextField"]
    return [
        c
        for c in candidates
        if not c.is_secure
        and _role(c) != "SecureTextField"
        and not (c.source == "ocr" and any(intersects(r, c.global_rect) for r in secure))
    ]


def _row_label(c: Candidate, visible: list[Candidate], *, title: bool = False) -> str:
    if not title and _role(c) not in _ACTIONS and not (_role(c) in _TEXT and _OPEN.fullmatch(c.label)):
        return c.label
    r = c.global_rect
    row = [t for t in visible if t.cid != c.cid and abs(t.global_rect.cy - r.cy) <= max(12, r.h * 0.55)]
    # The previous control separates adjacent columns or panes at the same height.
    left = max(
        (t.global_rect.right for t in row if _role(t) in _ACTIONS and t.global_rect.right <= r.x),
        default=-float("inf"),
    )
    words = [t for t in row if _role(t) in _TEXT and t.label]
    text = [t for t in words if left <= t.global_rect.cx < r.x]
    if title or (not text and not any(_role(t) in _ACTIONS for t in row)):
        text = [t for t in words if r.right <= t.global_rect.cx]
    labels = dict.fromkeys(t.label for t in sorted(text, key=lambda t: t.global_rect.x))
    return f"{c.label} | {' '.join(labels)}" if labels else c.label


def describe_rows(candidates: list[Candidate]) -> list[Candidate]:
    """Annotate prompt copies only. Never pass secure values or live handles to a planner."""
    visible = public_candidates(candidates)
    return [replace(c, label=_row_label(c, visible), ax_ref=None) for c in visible]


type _Details = tuple[frozenset[str], frozenset[int], frozenset[str]]


def _details(text: str) -> _Details:
    """Extract independent year, month and document-ID constraints from visible text."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(
        r"[〇零一二三四五六七八九]{4}(?=\s*年)",
        lambda m: m[0].translate(str.maketrans("〇零一二三四五六七八九", "00123456789")),
        text,
    )
    years = frozenset(re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", text))
    text = re.sub(r"\bmay(?=\s+(?:i|we|you)\b)", "", text)
    months = {_MONTHS[word] for word in re.findall(r"[a-z]+", text) if word in _MONTHS}
    months.update(
        _CHINESE_MONTHS.index(m) + 1
        for m in re.findall(r"([一二三四五六七八九十]{1,2})\s*月", text)
        if m in _CHINESE_MONTHS
    )
    for pattern in (
        r"(?<!\d)(0?[1-9]|1[0-2])\s*月",
        r"(?<!\d)(?:19|20)\d{2}[-/.](0?[1-9]|1[0-2])(?!\d)",
        r"(?<!\d)(0?[1-9]|1[0-2])[-/.](?:19|20)\d{2}(?!\d)",
    ):
        months.update(map(int, re.findall(pattern, text)))
    ids = {s for s in _ID.findall(text) if any(ch.isdigit() for ch in s) and s.split("-")[0] not in _MONTHS}
    ids.update(re.findall(r"(?:\bid\b|编号|文档号|#)\s*[:#]?\s*(\d+)", text))
    return years, frozenset(months), frozenset(ids)


def _conflict(requested: _Details, observed: _Details) -> bool:
    return any(a and b and a.isdisjoint(b) for a, b in zip(requested, observed, strict=True))


def match_goal_details(goal: str, target: Candidate, candidates: list[Candidate]) -> None:
    """Veto a conflicting row or ask when multiple visible rows fit the same request."""
    if target.is_secure or _role(target) == "SecureTextField":
        raise TaskStopped("Sensitive control", "blocked")
    if _role(target) not in _ACTIONS | _TEXT:
        return
    visible = public_candidates(candidates)
    if not any(c.cid == target.cid for c in visible):
        raise TaskStopped("Unavailable or sensitive control", "blocked")
    requested = _details(goal)
    selected = _details(_row_label(target, visible))
    if _conflict(requested, selected):
        raise TaskStopped("The selected row has a different date or document ID")
    if _OPEN.fullmatch(target.label) and any(a and not b for a, b in zip(requested, selected, strict=True)):
        raise TaskStopped("Cannot confirm the requested date or document ID on this row")
    if not any(selected):
        return

    def similar(c: Candidate) -> bool:
        return _role(c) == _role(target) and re.sub(r"\d+", "#", c.label.casefold()) == re.sub(
            r"\d+", "#", target.label.casefold()
        )

    for other in visible:
        if other.cid != target.cid and similar(other):
            details = _details(_row_label(other, visible))
            if not _conflict(requested, details) and (
                _conflict(selected, details)
                or (any(requested) and details == selected and other.global_rect != target.global_rect)
            ):
                raise TaskStopped("Which date or document ID should I open?")


def check_result_details(goal: str, before: PerceptionSnapshot, after: PerceptionSnapshot) -> str:
    """A conflicting new preview title vetoes completion. An ordinary list item proves nothing."""
    requested = _details(goal)
    if not any(requested):
        return ""

    def headers(snap: PerceptionSnapshot) -> set[str]:
        visible = public_candidates(snap.candidates)
        return {
            _row_label(c, visible, title=True)
            for c in visible
            if _role(c) in _TEXT and _RESULT.search(c.label)
        }

    titles = headers(after) - headers(before)
    a, b = before.frame.window, after.frame.window
    if (
        a
        and b
        and a.title != b.title
        and (_RESULT.search(b.title) or re.search(r"\b(?:open|preview)\b|预览|打开|查看", goal, re.I))
    ):
        titles.add(b.title)
    if any(_conflict(requested, _details(title)) for title in titles):
        raise TaskStopped("The preview title shows a different date or document ID")

    # Export only the verified year/month, never an arbitrary window title.
    for title in titles:
        observed = _details(title)
        if all(not wanted or wanted == actual for wanted, actual in zip(requested, observed, strict=True)):
            years, months, _ = requested
            if len(years) == len(months) == 1:
                return f"Preview {next(iter(years))}-{next(iter(months)):02}"
            return ""
    if re.search(r"preview title|预览标题", goal, re.I):
        raise TaskStopped("Could not confirm the requested date or document ID in a new preview title")
    return ""


def changed_rows(
    before: PerceptionSnapshot, after: PerceptionSnapshot, area: Candidate, direction: str
) -> bool:
    """Look for new rows or existing rows moving in the requested pane.

    A hover effect, spinner or change outside the pane is not scroll progress.
    """
    r = area.global_rect

    def rows(snap: PerceptionSnapshot):
        found = {}
        for c in public_candidates(snap.candidates):
            b = c.global_rect
            if not c.label or _role(c) not in _ACTIONS | _TEXT or not r.contains(b.cx, b.cy):
                continue
            found.setdefault((c.role, c.label), []).append(b.cy)
        return found

    old, new = rows(before), rows(after)
    if new.keys() - old.keys():
        return True
    sign = 1 if direction == "down" else -1
    return any(
        len(old[k]) == len(new[k]) == 1 and sign * (old[k][0] - new[k][0]) > 4
        for k in old.keys() & new.keys()
    )
