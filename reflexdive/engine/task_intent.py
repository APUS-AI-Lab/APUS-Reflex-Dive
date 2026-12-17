"""Bound the planner's input authority to the user's request."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property

from ..client.planner import PlannedAction
from ..types import Candidate
from .session import TaskStopped

_CLICK = re.compile(
    r"\b(click|open|preview|press|toggle|select|choose|tap|close|dismiss|skip|activate|switch|pause|play|chess|resume|enable|disable)\b"
    r"|点[击一下]|打开|选择|预览|按下|关闭|切换|跳过|播放|暂停|启用|下棋|对弈",
    re.I,
)
_OBSERVE = re.compile(
    r"\b(?:check (?:if|whether)|only (?:show|look|watch|point)|just (?:look|read|watch))\b|只(?:看|读|指|显示)"
    r"|\b(?:not|don't|don’t|never|without|no)\s+(?:(?:ever|actually)\s+)?"
    r"(?:click|press|open|close|dismiss|tap|select|choose|toggle|touch|act|scroll|swipe|play|activate|skip|enable|disable|switch|pause|resume|preview)"
    r"|(?:不要|别|禁止|不可|不得|不许)(?:再|继续|向上|向下)?(?:点|操作|打开|滚|滑|上滚|下滚|选择|按|关闭|切换|跳过|启用|播放|暂停|预览)",
    re.I,
)
_TYPE = re.compile(
    r"\b(?:type|enter|write|input|fill(?: in)?|search(?: for)?)\s+|(?:输入|填写|搜索|打字)\s*", re.I
)
_SEARCH_SUBMIT = re.compile(
    r"\b(?:and |then )?(?:submit|press (?:enter|return))\b|回车|提交搜索|执行搜索", re.I
)
_NEGATIVE = re.compile(r"\b(no|not|don't|don’t|never|without)\b|不要|禁止|别|不提交", re.I)
_UP = re.compile(r"\b(?:scroll|swipe) up\b|上滚|向上(?:滚|滑)", re.I)
_DOWN = re.compile(r"\b(?:scroll|swipe) down\b|下滚|向下(?:滚|滑)", re.I)
_NAMED_CLICK = re.compile(
    r"\b(?:click|tap|press|select|choose)\s+(?:on\s+)?(?:the\s+)?|(?:点击|点一下|按下|选择)\s*", re.I
)
_END_LABEL = re.compile(
    r"[,.!?;，。！？；]|\s+(?:then|and|until|once|when|after|before|to)\b|然后|接着|再点|一次", re.I
)
_QUOTED = re.compile(r"""["“‘'「『]([^"”’'」』]+)["”’'」』]""")
_OPTIONAL_SCROLL = re.compile(r"if (?:needed|necessary)|as needed|必要时|按需|需要时", re.I)


def _label(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _literal(goal: str) -> str:
    match = _TYPE.search(goal)
    if not match:
        return ""
    phrase = goal[match.end() :].strip()
    quoted = _QUOTED.match(phrase)
    if quoted:
        return quoted.group(1)
    # Only unambiguous literal requests. Never authorize a substring or a
    # value copied from a page or inferred from the planner's description.
    return (
        re.split(
            r"\s+(?:into|in|and|then|without)\s+|[,，。；;]|然后|并(?:按|提交|回车)|到(?:搜索框|输入框)",
            phrase,
            maxsplit=1,
            flags=re.I,
        )[0]
        .strip()
        .removesuffix(".")
    )


@dataclass(frozen=True)
class InputScope:
    goal: str

    @cached_property
    def instructions(self) -> str:
        # Text to be entered cannot itself authorize an action. A search's
        # explicit Enter is one field submission, not an extra button click.
        match = _TYPE.search(self.goal)
        if not match:
            return self.goal
        prefix, rest = self.goal[: match.end()], self.goal[match.end() :]
        rest = rest.replace(_literal(self.goal), "", 1)
        return prefix + re.sub(r"\bpress (?:enter|return)\b", "", rest, flags=re.I)

    @cached_property
    def named_clicks(self) -> tuple[str, ...]:
        labels = []
        for verb in _NAMED_CLICK.finditer(self.instructions):
            rest = self.instructions[verb.end() :]
            quoted = _QUOTED.match(rest)
            if quoted:
                labels.append(_label(quoted.group(1)))
                continue
            name = _label(_END_LABEL.split(rest, maxsplit=1)[0])
            name = re.sub(r"(?:\s+button|按钮)$", "", name).strip()
            # A relative description is resolved against a fresh screen.
            if name in {"matching", "matching button", "it", "that", "对应的", "它"}:
                name = ""
            labels.append(name)
        return tuple(labels)

    @property
    def click(self) -> bool:
        return bool(_CLICK.search(self.instructions) and not _OBSERVE.search(self.instructions))

    @property
    def direction(self) -> str:
        up, down = bool(_UP.search(self.instructions)), bool(_DOWN.search(self.instructions))
        return "" if up == down else "up" if up else "down"

    @property
    def requires_scroll(self) -> bool:
        return bool(self.direction and not _OPTIONAL_SCROLL.search(self.instructions))

    @property
    def typing(self) -> bool:
        return bool(_TYPE.search(self.goal) and not _OBSERVE.search(self.instructions))

    def check(self, step: PlannedAction, c: Candidate, actions: set[str], clicks: int) -> None:
        if step.action == "click":
            if not self.click:
                raise TaskStopped("A click was not requested. Clarify the desired action", "blocked")
            if self.named_clicks and (
                clicks >= len(self.named_clicks)
                or (self.named_clicks[clicks] and _label(c.label) != self.named_clicks[clicks])
            ):
                raise TaskStopped("The control does not match the next requested click", "blocked")
            if self.requires_scroll and "scroll" not in actions:
                scroll = (_UP if self.direction == "up" else _DOWN).search(self.instructions)
                if scroll.start() < _CLICK.search(self.instructions).start():
                    raise TaskStopped("Scroll first and locate the requested control again", "blocked")
        if step.action == "scroll":
            if _OBSERVE.search(self.instructions) or (self.direction and step.direction != self.direction):
                raise TaskStopped("The proposed scroll is outside the requested direction", "blocked")
        if step.action == "type":
            if (
                not self.typing
                or _NEGATIVE.search(self.goal[: _TYPE.search(self.goal).start()])
                or not step.text
                or any(ord(char) < 32 for char in step.text)
                or _literal(self.goal) != step.text
                or c.role not in ("TextField", "TextArea", "SearchField", "ComboBox")
                or (
                    step.submit
                    and (
                        c.role != "SearchField"
                        or _NEGATIVE.search(self.goal)
                        or not _SEARCH_SUBMIT.search(self.goal)
                    )
                )
            ):
                raise TaskStopped(
                    "Type the exact requested text. Search submission requires explicit approval", "blocked"
                )

    def remaining(self, actions: set[str], clicks: int) -> bool:
        return (
            (self.click and clicks < max(1, len(self.named_clicks)))
            or (self.typing and "type" not in actions)
            or (self.requires_scroll and "scroll" not in actions)
        )
