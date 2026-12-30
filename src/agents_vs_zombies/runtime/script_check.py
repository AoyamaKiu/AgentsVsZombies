"""Static AvZ2 C++20 script safety checker and optional 32-bit Clang syntax check."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Sequence

from agents_vs_zombies.runtime.config import RuntimeConfig, load_runtime_config


SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2}

# Water-plantable or non-soil cards that do not require an ALILY_PAD check.
_WATER_EXEMPT_PLANTS = frozenset(
    {
        "ALILY_PAD",
        "ACATTAIL",
        "ATANGLE_KELP",
        "ASEA_SHROOM",
        "ACOFFEE_BEAN",
        "AFUZZY",
    }
)

# 0-based pool rows in PE/FE scenes (1-based rows 3 and 4).
_POOL_ROWS_ZERO_BASED = frozenset({2, 3})
_LAND_ROWS_ZERO_BASED = frozenset({0, 1, 4, 5})

_HARNESS_FORBIDDEN_CALLS = ("AEnterGame", "ASetReloadMode", "ABackToMain")

_AVZ1_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("AvZ::", re.compile(r"\bAvZ::"), "检测到 AvZ1 命名空间 `AvZ::`，请迁移至 AvZ2 的 `A*` API"),
    ("SetTime(", re.compile(r"\bSetTime\s*\("), "检测到 AvZ1 函数 `SetTime(`，请改用 `AConnect(ATime(...), ...)`"),
    ("pao_operator", re.compile(r"\bpao_operator\b"), "检测到 AvZ1 全局对象 `pao_operator`，请改用 `aCobManager`"),
    ("ice_filler", re.compile(r"\bice_filler\b"), "检测到 AvZ1 全局对象 `ice_filler`，请改用 `aIceFiller`"),
    ("plant_fixer", re.compile(r"\bplant_fixer\b"), "检测到 AvZ1 全局对象 `plant_fixer`，请改用 `aPlantFixer`"),
    ("Card(", re.compile(r"(?<![A-Za-z0-9_:.])Card\s*\("), "检测到 AvZ1 函数 `Card(`，请改用 `ACard(`"),
    ("Shovel(", re.compile(r"(?<![A-Za-z0-9_:.])Shovel\s*\("), "检测到 AvZ1 函数 `Shovel(`，请改用 `ARemovePlant(`"),
)

_SELECT_CARDS_RE = re.compile(r"\bASelectCards\s*\(")
_REMOVE_PLANT_RE = re.compile(r"\bARemovePlant\s*\(")
_REJECT_TYPE_RE = re.compile(r"\b(?:AAsm::)?GetPlantRejectType\s*\(")
_IMITATER_RE = re.compile(r"^AM_[A-Z0-9_]+$")
_PLANT_CONST_RE = re.compile(r"^A[A-Z0-9_]+$")
_INT_LITERAL_RE = re.compile(r"^[+-]?\d+$")
_CLANG_DIAG_RE = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<col>\d+):\s*(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.+)$"
)
_CPP_RAW_PREFIX_RE = re.compile(r'(?:u8|u|U|L)?R"([^()\s\\]{0,16})\(')

# AvZ2 skips connections before the starting time and uses a separate pre-flag countdown.
# https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L10-L19
# https://github.com/vector-wlc/AsmVsZombies/blob/aa6be5262e8d5641f6b3320a577a9bd4e13ffa94/src/avz_time_queue.cpp#L51-L59
_TIMED_CONNECT_RE = re.compile(
    r"\bA?Connect\s*(?P<open>\()\s*(?:ATime\s*\(\s*)?(?P<wave>\w+)\s*,\s*"
)
_NEGATIVE_TIME_RE = re.compile(r"-\s*(?:[1-9]\d*|[A-Za-z_]\w*)\s*[,)]")
_RESUME_INIT_RE = re.compile(r"\b(?:aIceFiller\s*\.\s*Start|aCobManager\s*\.\s*(?:AutoSetList|SetList))\s*\(")
_REFRESH_LIMIT_RE = re.compile(r"\bRefreshCountdown\s*\(\s*\)\s*<=?\s*200(?=\s*(?:[);,&|?:]|$))")
_FLAG_LOOP_RE = re.compile(r":\s*\{\s*(?:9\s*,\s*19|19\s*,\s*9)\s*,?\s*\}\s*$")
_WAVE_EXPR = r"\b(?:w|wave|(?:ANowWave|Wave)\s*\(\s*\))"
_FLAG_TEST_RE = re.compile(_WAVE_EXPR + r"\s*==\s*(?:9|19)\b")
_FLAG_REV_TEST_RE = re.compile(r"\b(?:9|19)\s*==\s*(?:w|wave|(?:ANowWave|Wave)\s*\(\s*\))")
_FLAG_EXIT_RE = re.compile(_WAVE_EXPR + r"\s*!=\s*(?:9|19)\s*\|\|")
_PRE_FLAG_WHILE_RE = re.compile(r"\bwhile\s*\(")
_PRE_FLAG_WAVE_VAR_TEST_RE = re.compile(
    r"\b(?:ANowWave|Wave)\s*\(\s*\)\s*==\s*(?:w|wave)\b|\b(?:w|wave)\s*==\s*(?:ANowWave|Wave)\s*\(\s*\)"
)
_HUGE_WAVE_COUNTDOWN_RE = re.compile(r"\bHugeWaveCountdown\s*\(")

# Valid AvZ2 awaitable callables / primitives (avz_coroutine.h & avz_types.h).
_VALID_AWAITABLE_CALLS = frozenset(
    {
        "ADelay",
        "ATime",
        "AUntil",
        "ANowDelayTime",
        "AWaitUntil",
        "ARelativeTime",
        "ATimeOffset",
        "std::suspend_always",
        "std::suspend_never",
        "suspend_always",
        "suspend_never",
        "std::move",
        "std::forward",
    }
)
_CPP_SCALAR_CASTS = frozenset(
    {"bool", "char", "double", "float", "int", "long", "short", "signed", "unsigned"}
)
_CO_AWAIT_CALL_RE = re.compile(r"\bco_await\s+((?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)\s*\(")

# Soft maintainability thresholds (non-blocking P2 advisories).
_MAX_ZOMBIE_SCAN_LOOPS = 5
_MAX_COROUTINE_LAUNCHES = 5
_MAX_COB_WAIT_COROUTINES = 1
_MAX_EFFECTIVE_LINES = 600
_ZOMBIE_SCAN_RE = re.compile(r"\baAliveZombieFilter\b|\bZombieArray\s*\(")
_CORO_TOKEN_RE = re.compile(r"\b(if|ACoLaunch)\b")
_IF_CONSTEXPR_RE = re.compile(r"constexpr\b")
_ELSE_PREFIX_RE = re.compile(r"else\b")
_IF_AFTER_ELSE_RE = re.compile(r"if\b")
_LOOP_HEADER_RE = re.compile(r"(?:for|while|switch)\b")
_NAMED_CALLABLE_RE = re.compile(
    r"^(?:&\s*)?((?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)(?:\s*\(.*\))?$",
    re.DOTALL,
)
_SINGLE_RETURN_CALL_LAMBDA_RE = re.compile(
    r"^\[[^\]]*\]\s*(?:\([^)]*\))?(?:\s*mutable)?(?:\s*->\s*[^{]+)?\{\s*"
    r"return\s+((?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)\s*\(",
    re.DOTALL,
)
_EXCLUDED_CALLABLE_WRAPPERS = frozenset(
    {
        "std::bind",
        "std::move",
        "std::forward",
        "std::ref",
        "std::cref",
        "std::make_shared",
    }
)
_CO_AWAIT_RE = re.compile(r"\bco_await\b")
_COB_RECOVER_RE = re.compile(r"\b(?:CountReadyCobs|GetRecoverList|GetRoofRecoverList)\b")


@dataclass(frozen=True)
class ScriptFinding:
    """Single static or compiler diagnostic finding."""

    level: str  # "P0" | "P1" | "P2"
    rule: str
    message: str
    line: int | None = None
    col: int | None = None
    snippet: str | None = None

    def to_dict(self) -> dict:
        data: dict = {
            "level": self.level,
            "rule": self.rule,
            "message": self.message,
        }
        if self.line is not None:
            data["line"] = self.line
        if self.col is not None:
            data["col"] = self.col
        if self.snippet:
            data["snippet"] = self.snippet
        return data


@dataclass(frozen=True)
class ScriptCheckReport:
    """Aggregated check result for a single AvZ2 C++ strategy script."""

    script: str
    findings: tuple[ScriptFinding, ...] = field(default_factory=tuple)
    compile_checked: bool = False
    compile_skipped_reason: str | None = None

    @property
    def p0_count(self) -> int:
        return sum(1 for f in self.findings if f.level == "P0")

    @property
    def p1_count(self) -> int:
        return sum(1 for f in self.findings if f.level == "P1")

    @property
    def p2_count(self) -> int:
        return sum(1 for f in self.findings if f.level == "P2")

    @property
    def ok(self) -> bool:
        return self.p0_count == 0

    def to_dict(self) -> dict:
        return {
            "script": self.script,
            "ok": self.ok,
            "counts": {
                "P0": self.p0_count,
                "P1": self.p1_count,
                "P2": self.p2_count,
            },
            "compile_checked": self.compile_checked,
            "compile_skipped_reason": self.compile_skipped_reason,
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


def strip_comments_and_strings(source: str) -> str:
    """Replace C++ comments and string/char literals with spaces while preserving offsets."""
    n = len(source)
    out = list(source)
    i = 0

    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""

        # Line comment: //...
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                if out[i] != "\r":
                    out[i] = " "
                i += 1
            continue

        # Block comment: /* ... */
        if ch == "/" and nxt == "*":
            out[i] = " "
            out[i + 1] = " "
            i += 2
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    out[i] = " "
                    out[i + 1] = " "
                    i += 2
                    break
                if out[i] not in ("\n", "\r"):
                    out[i] = " "
                i += 1
            continue

        # Raw string literal: R"delim(...)delim"
        if ch in ("R", "u", "U", "L"):
            raw_match = _CPP_RAW_PREFIX_RE.match(source, i)
            if raw_match:
                delim = raw_match.group(1)
                terminator = f'){delim}"'
                end_idx = source.find(terminator, raw_match.end())
                stop = n if end_idx == -1 else end_idx + len(terminator)
                for k in range(i, stop):
                    if out[k] not in ("\n", "\r"):
                        out[k] = " "
                i = stop
                continue

        # Regular string literal: "..."
        if ch == '"':
            out[i] = " "
            i += 1
            while i < n:
                c = source[i]
                if c == "\\" and i + 1 < n:
                    if out[i] not in ("\n", "\r"):
                        out[i] = " "
                    i += 1
                    if out[i] not in ("\n", "\r"):
                        out[i] = " "
                    i += 1
                    continue
                if out[i] not in ("\n", "\r"):
                    out[i] = " "
                i += 1
                if c == '"':
                    break
            continue

        # Char literal: '...' (skip C++14 digit separators like 1'000)
        if ch == "'":
            prev = source[i - 1] if i > 0 else ""
            if prev.isalnum() and nxt.isalnum():
                i += 1
                continue
            out[i] = " "
            i += 1
            while i < n:
                c = source[i]
                if c == "\\" and i + 1 < n:
                    if out[i] not in ("\n", "\r"):
                        out[i] = " "
                    i += 1
                    if out[i] not in ("\n", "\r"):
                        out[i] = " "
                    i += 1
                    continue
                if out[i] not in ("\n", "\r"):
                    out[i] = " "
                i += 1
                if c == "'":
                    break
            continue

        i += 1

    return "".join(out)


def _offset_to_line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    last_nl = text.rfind("\n", 0, offset)
    col = offset + 1 if last_nl == -1 else offset - last_nl
    return line, col


def _line_snippet(lines: Sequence[str], line: int | None) -> str | None:
    if line is None or not (1 <= line <= len(lines)):
        return None
    return lines[line - 1].strip()


def _find_matching(code: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(open_idx, len(code)):
        ch = code[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _split_top_level_args(segment: str) -> list[str]:
    args: list[str] = []
    start = 0
    paren = brace = bracket = 0
    angle = 0
    for i, ch in enumerate(segment):
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        elif ch == "<":
            # Only treat '<' as template open when not part of '<<' or '<='
            prev = segment[i - 1] if i > 0 else ""
            nxt = segment[i + 1] if i + 1 < len(segment) else ""
            if prev not in ("<", " ") and nxt not in ("<", "="):
                angle += 1
        elif ch == ">":
            prev = segment[i - 1] if i > 0 else ""
            nxt = segment[i + 1] if i + 1 < len(segment) else ""
            if angle > 0 and prev not in ("-", "=") and nxt != "=":
                angle -= 1
        elif ch == "," and paren == 0 and brace == 0 and bracket == 0 and angle == 0:
            args.append(segment[start:i])
            start = i + 1
    tail = segment[start:]
    if tail.strip():
        args.append(tail)
    return args


def _check_select_cards(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    for match in _SELECT_CARDS_RE.finditer(code):
        open_paren = match.end() - 1
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1:
            continue
        inner = code[open_paren + 1 : close_paren]
        args = _split_top_level_args(inner)
        if not args:
            continue
        first_arg = args[0].strip()
        brace_open = first_arg.find("{")
        if brace_open == -1 or not first_arg.endswith("}"):
            continue
        # Only inspect initializer lists or explicit vector/initializer_list wrappers
        prefix = first_arg[:brace_open].strip()
        if prefix and "vector" not in prefix and "initializer_list" not in prefix:
            continue
        list_body = first_arg[brace_open + 1 : -1]
        cards = [item.strip() for item in _split_top_level_args(list_body) if item.strip()]
        line, col = _offset_to_line_col(code, match.start())
        snippet = _line_snippet(orig_lines, line)

        if len(cards) > 10:
            findings.append(
                ScriptFinding(
                    level="P0",
                    rule="card_count_exceeded",
                    message=f"ASelectCards 选卡数量为 {len(cards)} 张，超过上限 10 张。",
                    line=line,
                    col=col,
                    snippet=snippet,
                )
            )

        imitaters = [card for card in cards if _IMITATER_RE.match(card)]
        if len(imitaters) >= 2:
            names = ", ".join(imitaters)
            findings.append(
                ScriptFinding(
                    level="P0",
                    rule="multiple_imitaters",
                    message=f"ASelectCards 含 {len(imitaters)} 张模仿者卡（{names}），单轮至多允许 1 张。",
                    line=line,
                    col=col,
                    snippet=snippet,
                )
            )

        seen_non_imitater: set[str] = set()
        reported_dup: set[str] = set()
        for card in cards:
            if _IMITATER_RE.match(card):
                continue
            if card in seen_non_imitater and card not in reported_dup:
                reported_dup.add(card)
                findings.append(
                    ScriptFinding(
                        level="P1",
                        rule="duplicate_card",
                        message=f"ASelectCards 存在重复非模仿者卡片「{card}」。",
                        line=line,
                        col=col,
                        snippet=snippet,
                    )
                )
            seen_non_imitater.add(card)


def _check_remove_plant_overload(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    for match in _REMOVE_PLANT_RE.finditer(code):
        open_paren = match.end() - 1
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1:
            continue
        inner = code[open_paren + 1 : close_paren]
        args = _split_top_level_args(inner)
        if len(args) != 3:
            continue
        third = args[2].strip()
        if not (third.startswith("{") and third.endswith("}")):
            continue
        items = [item.strip() for item in _split_top_level_args(third[1:-1]) if item.strip()]
        if len(items) == 1:
            line, col = _offset_to_line_col(code, match.start())
            findings.append(
                ScriptFinding(
                    level="P1",
                    rule="remove_plant_single_brace",
                    message=(
                        f"ARemovePlant 第三参数使用单元素花括号 {third}，会命中 int 重载并退化为优先删除策略；"
                        f"请改写为 std::vector<int>{third}。"
                    ),
                    line=line,
                    col=col,
                    snippet=_line_snippet(orig_lines, line),
                )
            )


def _check_harness_decoupling(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    pattern = re.compile(r"\b(" + "|".join(_HARNESS_FORBIDDEN_CALLS) + r")\s*\(")
    for match in pattern.finditer(code):
        fn_name = match.group(1)
        line, col = _offset_to_line_col(code, match.start())
        findings.append(
            ScriptFinding(
                level="P1",
                rule="harness_decoupling",
                message=(
                    f"纯策略脚本直接调用了 `{fn_name}(`，可能与 libagent_harness.a 的生命周期托管冲突；"
                    "请移除并交由运行器控制。"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )


def _check_avz1_legacy(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    for token, pattern, message in _AVZ1_PATTERNS:
        for match in pattern.finditer(code):
            line, col = _offset_to_line_col(code, match.start())
            findings.append(
                ScriptFinding(
                    level="P0",
                    rule="avz1_legacy_api",
                    message=message,
                    line=line,
                    col=col,
                    snippet=_line_snippet(orig_lines, line),
                )
            )


def _enclosing_block_slice(code: str, offset: int) -> str:
    """Return the innermost enclosing `{ ... }` body around offset, or a line window."""
    depth = 0
    open_idx = -1
    for i in range(offset, -1, -1):
        ch = code[i]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                open_idx = i
                break
            depth -= 1
    if open_idx != -1:
        close_idx = _find_matching(code, open_idx, "{", "}")
        if close_idx != -1:
            return code[open_idx : close_idx + 1]
    start = max(0, offset - 400)
    end = min(len(code), offset + 200)
    return code[start:end]


def _has_lily_pad_guard(code: str, match_start: int, line: int) -> bool:
    """Check whether ALILY_PAD is referenced in the enclosing block or nearby lines."""
    block = _enclosing_block_slice(code, match_start)
    if re.search(r"\bALILY_PAD\b", block):
        return True
    lines = code.splitlines()
    win_start = max(0, line - 16)
    win_end = min(len(lines), line + 3)
    window = "\n".join(lines[win_start:win_end])
    return bool(re.search(r"\bALILY_PAD\b", window))


def _check_pool_reject_type(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    for match in _REJECT_TYPE_RE.finditer(code):
        open_paren = match.end() - 1
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1:
            continue
        inner = code[open_paren + 1 : close_paren]
        args = _split_top_level_args(inner)
        if len(args) < 3:
            continue
        card_arg = args[0].strip()
        row_arg = args[1].strip()
        if not _PLANT_CONST_RE.match(card_arg) or card_arg in _WATER_EXEMPT_PLANTS:
            continue

        row_is_literal = bool(_INT_LITERAL_RE.match(row_arg))
        row_val = int(row_arg) if row_is_literal else None
        if row_is_literal and row_val in _LAND_ROWS_ZERO_BASED:
            continue

        is_pool_literal = row_is_literal and row_val in _POOL_ROWS_ZERO_BASED
        # For explicit pool rows (0-based 2 or 3 -> 1-based 3 or 4), warn for any land plant.
        # For dynamic rows, warn specifically for ADOOM_SHROOM (most common water-doom trap).
        if not is_pool_literal and card_arg != "ADOOM_SHROOM":
            continue

        line, col = _offset_to_line_col(code, match.start())
        if _has_lily_pad_guard(code, match.start(), line):
            continue

        findings.append(
            ScriptFinding(
                level="P1",
                rule="pool_reject_type_pad",
                message=(
                    f"检测到对「{card_arg}」调用 GetPlantRejectType 且附近未见 ALILY_PAD 判断；"
                    "空水格无睡莲时恒返回拒绝，请先检测睡莲并改查 GetPlantRejectType(ALILY_PAD, r, c)。"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )


def _statement_end(code: str, start: int) -> int:
    """Return the index of the terminating top-level semicolon."""
    paren = brace = bracket = 0
    for i in range(start, len(code)):
        ch = code[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        elif ch == ";" and paren == 0 and brace == 0 and bracket == 0:
            return i
    return len(code)


def _pre_flag_blocks(code: str):
    """Limit wave context to the associated loop or conditional, including unbraced bodies."""
    for match in re.finditer(r"\b(for|if)\s*\(", code):
        end = _find_matching(code, match.end() - 1, "(", ")")
        if end == -1:
            continue
        condition = code[match.end():end]
        if match[1] == "for":
            if not _FLAG_LOOP_RE.search(condition):
                continue
        elif not _FLAG_TEST_RE.search(condition):
            # In "wave != 9 || ...", only the right operand is specific to wave 9.
            if guard := _FLAG_EXIT_RE.search(condition):
                yield match.end() + guard.end(), end
            continue
        body = end + 1
        while body < len(code) and code[body].isspace():
            body += 1
        if code.startswith("{", body):
            yield match.start(), _find_matching(code, body, "{", "}")
        else:
            yield match.start(), _statement_end(code, body)


def _check_co_await_calls(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    """Intercept `co_await SomeCoroutine(...)` misuse (must use `ACoLaunch` in AvZ2)."""
    for match in _CO_AWAIT_CALL_RE.finditer(code):
        raw_ident = match.group(1)
        ident = raw_ident[2:] if raw_ident.startswith("::") else raw_ident
        if ident in _VALID_AWAITABLE_CALLS or ident in _CPP_SCALAR_CASTS:
            continue
        open_paren = match.end() - 1
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1:
            continue
        after = close_paren + 1
        while after < len(code) and code[after].isspace():
            after += 1
        # Only flag bare `co_await Ident(...);` statements, not arithmetic or compound expressions.
        if after >= len(code) or code[after] != ";":
            continue
        line, col = _offset_to_line_col(code, match.start())
        findings.append(
            ScriptFinding(
                level="P0",
                rule="co_await_coroutine_call",
                message=(
                    f"检测到 `co_await {raw_ident}(...)` 疑似直接等待子协程或非可等待调用；"
                    "AvZ2 的 `ACoroutine` 不支持直接 `co_await`（`promise_type::await_transform` "
                    "仅接受 `int`、`ATime` 与零参谓词），请改用 `ACoLaunch(...)` 或 `AConnect(...)` 启动。"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )


def _check_wave_connections(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    initializers = list(_RESUME_INIT_RE.finditer(code))
    countdowns = list(_REFRESH_LIMIT_RE.finditer(code))
    whiles = list(_PRE_FLAG_WHILE_RE.finditer(code))
    if not initializers and not countdowns and not whiles:
        return

    # A nested timed connection has its own wave, even inside a pre-flag callback.
    connections = []
    for match in _TIMED_CONNECT_RE.finditer(code):
        end = _find_matching(code, match.start("open"), "(", ")")
        if end != -1:
            connections.append((match, end))

    def enclosing_call(pos):
        return next((m for m, end in reversed(connections) if m.end() <= pos < end), None)

    def advise(level, pos, rule, message):
        line, col = _offset_to_line_col(code, pos)
        findings.append(ScriptFinding(level, rule, message, line, col, _line_snippet(orig_lines, line)))

    for init in initializers:
        call = enclosing_call(init.start())
        if call and call["wave"] == "1" and _NEGATIVE_TIME_RE.match(code, call.end()):
            advise("P1", init.start(), "resume_init_in_w1_connect",
                   "使用 --resume-save 从 w2 或后续波次续档时会跳过首波负时刻的初始化。"
                   "建议移至 AScript() 顶层的 ASelectCards(...) 之后，或在续档时立即初始化。")

    blocks = list(_pre_flag_blocks(code)) if (countdowns or whiles) else []

    def is_pre_flag_pos(pos: int) -> bool:
        call = enclosing_call(pos)
        if call and call["wave"].isdigit():
            return call["wave"] in ("9", "19")
        return any(start <= pos < end for start, end in blocks)

    for countdown in countdowns:
        if is_pre_flag_pos(countdown.start()):
            advise("P1", countdown.start(), "flag_prewave_refresh_countdown",
                   "w9/w19 等待清场时 RefreshCountdown() 停在 1，收尾会提前退出。"
                   "请改判 HugeWaveCountdown() > 0，并保留 ANowWave() != w 守卫。")

    for loop_match in whiles:
        open_paren = loop_match.end() - 1
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1:
            continue
        body_start = close_paren + 1
        while body_start < len(code) and code[body_start].isspace():
            body_start += 1
        # Skip `do { ... } while (...);` tails where the statement ends immediately.
        if body_start >= len(code) or code[body_start] == ";":
            continue
        if code[body_start] == "{":
            body_end = _find_matching(code, body_start, "{", "}")
            if body_end == -1:
                body_end = len(code) - 1
        else:
            body_end = _statement_end(code, body_start)

        cond = code[open_paren + 1 : close_paren]
        body = code[body_start : body_end + 1]
        cond_is_flag_test = bool(_FLAG_TEST_RE.search(cond) or _FLAG_REV_TEST_RE.search(cond))
        if not cond_is_flag_test:
            if not is_pre_flag_pos(loop_match.start()):
                continue
            if not (_PRE_FLAG_WAVE_VAR_TEST_RE.search(cond) or _CO_AWAIT_RE.search(body)):
                continue

        if _HUGE_WAVE_COUNTDOWN_RE.search(cond) or _HUGE_WAVE_COUNTDOWN_RE.search(body):
            continue
        advise("P2", loop_match.start(), "flag_prewave_cleanup_guard",
               "w9/w19 收尾循环未检测到 HugeWaveCountdown() 判断；"
               "旗帜波前清场阶段建议在循环条件或循环体内补充 HugeWaveCountdown() > 0 提前退出守卫，"
               "以免刷新倒计时启动后仍继续滞留或重复补炮。")


def _classify_co_launch_target(inner: str) -> str | None:
    """Return a canonical callable name for deduplication, or None for anonymous lambdas."""
    args = _split_top_level_args(inner)
    if not args:
        return None
    first = args[0].strip()
    if not first:
        return None

    direct = _NAMED_CALLABLE_RE.match(first)
    if direct:
        name = direct.group(1)
        norm = name[2:] if name.startswith("::") else name
        if norm not in _EXCLUDED_CALLABLE_WRAPPERS:
            return norm

    # Recognize thin lambda wrappers like `ACoLaunch([w] { return EndingCleanup(w); })`.
    if first.startswith("["):
        lam = _SINGLE_RETURN_CALL_LAMBDA_RE.match(first)
        if lam:
            open_paren = lam.end() - 1
            close_paren = _find_matching(first, open_paren, "(", ")")
            if close_paren != -1:
                tail = first[close_paren + 1 :].strip()
                if re.fullmatch(r";\s*}", tail):
                    name = lam.group(1)
                    norm = name[2:] if name.startswith("::") else name
                    if norm not in _EXCLUDED_CALLABLE_WRAPPERS:
                        return norm
    return None


def _skip_ws(code: str, pos: int, limit: int) -> int:
    while pos < limit and code[pos].isspace():
        pos += 1
    return pos


def _parse_coro_branch(
    code: str,
    pos: int,
    limit: int,
    offsets: list[int],
) -> tuple[set[str], int, int]:
    pos = _skip_ws(code, pos, limit)
    if pos >= limit:
        return set(), 0, limit

    if code[pos] == "{":
        close_brace = _find_matching(code, pos, "{", "}")
        end = limit if close_brace == -1 else min(limit, close_brace)
        named, anon = _analyze_coro_range(code, pos + 1, end, offsets)
        next_pos = limit if close_brace == -1 else min(limit, close_brace + 1)
        return named, anon, next_pos

    if_match = _IF_AFTER_ELSE_RE.match(code, pos, limit)
    if if_match:
        return _parse_coro_if_chain(code, if_match.start(), limit, offsets)

    loop_match = _LOOP_HEADER_RE.match(code, pos, limit)
    if loop_match:
        cur = _skip_ws(code, loop_match.end(), limit)
        if cur < limit and code[cur] == "(":
            close_paren = _find_matching(code, cur, "(", ")")
            if close_paren != -1 and close_paren < limit:
                h_named, h_anon = _analyze_coro_range(code, cur + 1, close_paren, offsets)
                b_named, b_anon, next_pos = _parse_coro_branch(code, close_paren + 1, limit, offsets)
                return h_named | b_named, h_anon + b_anon, next_pos

    stmt_end = min(limit, _statement_end(code, pos) + 1)
    named, anon = _analyze_coro_range(code, pos, stmt_end, offsets)
    return named, anon, stmt_end


def _parse_coro_if_chain(
    code: str,
    if_start: int,
    limit: int,
    offsets: list[int],
) -> tuple[set[str], int, int]:
    cur = if_start
    branches: list[tuple[set[str], int]] = []
    cond_named: set[str] = set()
    cond_anon = 0

    while True:
        # Advance past `if` (and optional `constexpr`).
        after_if = cur + 2
        cur = _skip_ws(code, after_if, limit)
        constexpr_match = _IF_CONSTEXPR_RE.match(code, cur, limit)
        if constexpr_match:
            cur = _skip_ws(code, constexpr_match.end(), limit)
        if cur >= limit or code[cur] != "(":
            return cond_named, cond_anon, max(cur, if_start + 2)
        close_paren = _find_matching(code, cur, "(", ")")
        if close_paren == -1 or close_paren >= limit:
            return cond_named, cond_anon, limit
        c_named, c_anon = _analyze_coro_range(code, cur + 1, close_paren, offsets)
        cond_named |= c_named
        cond_anon += c_anon

        b_named, b_anon, next_pos = _parse_coro_branch(code, close_paren + 1, limit, offsets)
        branches.append((b_named, b_anon))
        cur = _skip_ws(code, next_pos, limit)

        else_match = _ELSE_PREFIX_RE.match(code, cur, limit)
        if not else_match:
            break
        after_else = _skip_ws(code, else_match.end(), limit)
        next_if = _IF_AFTER_ELSE_RE.match(code, after_else, limit)
        if next_if:
            cur = next_if.start()
            continue
        e_named, e_anon, cur = _parse_coro_branch(code, after_else, limit, offsets)
        branches.append((e_named, e_anon))
        break

    best_named: set[str] = set()
    best_anon = 0
    best_score = -1
    for b_named, b_anon in branches:
        score = len(b_named) + b_anon
        if score > best_score or (score == best_score and b_anon > best_anon):
            best_score = score
            best_named = b_named
            best_anon = b_anon
    return cond_named | best_named, cond_anon + best_anon, cur


def _analyze_coro_range(
    code: str,
    start: int,
    end: int,
    offsets: list[int],
) -> tuple[set[str], int]:
    named: set[str] = set()
    anon = 0
    pos = start
    while pos < end:
        match = _CORO_TOKEN_RE.search(code, pos, end)
        if not match:
            break
        tok = match.group(1)
        tok_start = match.start()
        if tok == "if":
            prev_ch = code[tok_start - 1] if tok_start > 0 else ""
            if prev_ch == ".":
                pos = match.end()
                continue
            c_named, c_anon, next_pos = _parse_coro_if_chain(code, tok_start, end, offsets)
            if c_named:
                # Choose worst-case overlap already folded in _parse_coro_if_chain; merge unique names.
                named |= c_named
            anon += c_anon
            pos = next_pos if next_pos > tok_start else match.end()
            continue

        # tok == "ACoLaunch"
        prev_ch = code[tok_start - 1] if tok_start > 0 else ""
        if prev_ch == ".":
            pos = match.end()
            continue
        open_paren = _skip_ws(code, match.end(), end)
        if open_paren >= end or code[open_paren] != "(":
            pos = match.end()
            continue
        close_paren = _find_matching(code, open_paren, "(", ")")
        if close_paren == -1 or close_paren >= end:
            pos = match.end()
            continue
        offsets.append(tok_start)
        target = _classify_co_launch_target(code[open_paren + 1 : close_paren])
        if target is not None:
            named.add(target)
        else:
            anon += 1
        pos = close_paren + 1

    return named, anon


def _count_coroutine_launches(code: str) -> tuple[int, list[int]]:
    """Count effective ACoLaunch launches (dedup named callables, max across if/else chains)."""
    offsets: list[int] = []
    named, anon = _analyze_coro_range(code, 0, len(code), offsets)
    return len(named) + anon, offsets


def _check_anti_bloat(code: str, orig_lines: Sequence[str], findings: list[ScriptFinding]) -> None:
    """Emit non-blocking P2 advisories for repeated scans, coroutine stacking, and script bloat."""
    zombie_scans = list(_ZOMBIE_SCAN_RE.finditer(code))
    if len(zombie_scans) > _MAX_ZOMBIE_SCAN_LOOPS:
        line, col = _offset_to_line_col(code, zombie_scans[0].start())
        findings.append(
            ScriptFinding(
                level="P2",
                rule="repeated_zombie_scan",
                message=(
                    f"检测到 {len(zombie_scans)} 处僵尸遍历（建议上限 {_MAX_ZOMBIE_SCAN_LOOPS}），"
                    "建议在 Layer 3 收口为统一只读查询函数（如 QueryLaneThreat），避免各处过滤口径漂移"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )

    effective_launches, launch_offsets = _count_coroutine_launches(code)
    if effective_launches > _MAX_COROUTINE_LAUNCHES:
        first_offset = launch_offsets[0] if launch_offsets else 0
        line, col = _offset_to_line_col(code, first_offset)
        findings.append(
            ScriptFinding(
                level="P2",
                rule="excessive_coroutines",
                message=(
                    f"检测到 {effective_launches} 处去重后的 ACoLaunch 协程启动（建议上限 {_MAX_COROUTINE_LAUNCHES}），"
                    "请核查是否存在层叠补丁协程；优先回到 L0/L1 核对炮表或微调时机与落点"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )

    cob_wait_hits: list[tuple[int, int]] = []
    for match in _CO_AWAIT_RE.finditer(code):
        end = _statement_end(code, match.end())
        span = code[match.end() : end]
        if _COB_RECOVER_RE.search(span):
            cob_wait_hits.append(_offset_to_line_col(code, match.start()))
    if len(cob_wait_hits) > _MAX_COB_WAIT_COROUTINES:
        line, col = cob_wait_hits[0]
        findings.append(
            ScriptFinding(
                level="P2",
                rule="cob_wait_coroutine",
                message=(
                    f"检测到 {len(cob_wait_hits)} 处协程内 co_await 轮询玉米炮冷却（首处 L{line}，建议上限 {_MAX_COB_WAIT_COROUTINES}），"
                    "多处等炮易引发下游空炸/点冰连锁漂移；请先在 .pvzt 核查上游炮表守恒（L0）并收口为单一收尾状态机"
                ),
                line=line,
                col=col,
                snippet=_line_snippet(orig_lines, line),
            )
        )

    effective_lines = sum(1 for ln in code.splitlines() if ln.strip())
    if effective_lines > _MAX_EFFECTIVE_LINES:
        findings.append(
            ScriptFinding(
                level="P2",
                rule="script_bloat",
                message=(
                    f"有效代码行数为 {effective_lines} 行（建议上限 {_MAX_EFFECTIVE_LINES}），"
                    "存在过度补丁风险；建议按三层分区（精简主循环 / 特波隔离 / 只读遍历）重构后再迭代"
                ),
            )
        )


def run_static_checks(source: str) -> list[ScriptFinding]:
    """Run all pure-Python offline static checks on an AvZ2 C++ source string."""
    orig_lines = source.splitlines()
    code = strip_comments_and_strings(source)
    findings: list[ScriptFinding] = []
    _check_select_cards(code, orig_lines, findings)
    _check_remove_plant_overload(code, orig_lines, findings)
    _check_harness_decoupling(code, orig_lines, findings)
    _check_avz1_legacy(code, orig_lines, findings)
    _check_pool_reject_type(code, orig_lines, findings)
    _check_co_await_calls(code, orig_lines, findings)
    _check_wave_connections(code, orig_lines, findings)
    _check_anti_bloat(code, orig_lines, findings)
    return findings


def _is_filtered_warning(file_path: str, severity: str, message: str) -> bool:
    if severity != "warning":
        return False
    norm = file_path.replace("\\", "/").lower()
    return (
        (norm.endswith("/avz_time_queue.h") or norm == "avz_time_queue.h")
        and "-Wsign-compare" in message
    )


def _is_in_dir(file_path: str, base_dir: Path) -> bool:
    try:
        cand = Path(file_path)
        if not cand.is_absolute():
            return False
        cand_norm = os.path.normcase(os.path.normpath(str(cand)))
        base_norm = os.path.normcase(os.path.normpath(str(base_dir)))
        return cand_norm == base_norm or cand_norm.startswith(base_norm + os.sep)
    except Exception:
        return False


def parse_clang_diagnostics(
    stderr_text: str,
    *,
    script_label: str,
    staged_path: Path | None = None,
    avz_inc_dir: Path | None = None,
) -> list[ScriptFinding]:
    """Parse Clang stderr output, filtering upstream avz_time_queue.h -Wsign-compare warnings."""
    findings: list[ScriptFinding] = []
    skip_notes_for_filtered = False
    staged_norm = (
        os.path.normcase(os.path.normpath(str(staged_path))) if staged_path is not None else None
    )

    for raw_line in stderr_text.splitlines():
        match = _CLANG_DIAG_RE.match(raw_line)
        if not match:
            continue
        file_str = match.group("file").strip()
        line_no = int(match.group("line"))
        col_no = int(match.group("col"))
        sev = match.group("sev")
        msg = match.group("msg").strip()

        if sev == "note":
            if skip_notes_for_filtered:
                continue
            continue

        if avz_inc_dir is None and _is_filtered_warning(file_str, sev, msg):
            skip_notes_for_filtered = True
            continue
        skip_notes_for_filtered = False

        if staged_norm is not None:
            file_norm = os.path.normcase(os.path.normpath(file_str))
            display_file = script_label if file_norm == staged_norm else file_str
        else:
            display_file = file_str

        if sev in ("error", "fatal error"):
            findings.append(
                ScriptFinding(
                    level="P0",
                    rule="clang_error",
                    message=f"Clang 编译错误（{display_file}）：{msg}",
                    line=line_no,
                    col=col_no,
                )
            )
        elif sev == "warning":
            # Suppress noisy upstream AvZ2 header warnings outside the user script.
            if avz_inc_dir is not None and _is_in_dir(file_str, avz_inc_dir):
                continue
            findings.append(
                ScriptFinding(
                    level="P2",
                    rule="clang_warning",
                    message=f"Clang 编译警告（{display_file}）：{msg}",
                    line=line_no,
                    col=col_no,
                )
            )
    return findings


def _pick_ascii_temp_parent(config: RuntimeConfig) -> Path | None:
    for cand in (config.build_dir, Path(tempfile.gettempdir())):
        if str(cand).isascii():
            try:
                cand.mkdir(parents=True, exist_ok=True)
                return cand
            except OSError:
                continue
    return None


def _run_clang_syntax_check(
    script_path: Path,
    *,
    root: Path | None = None,
    config_path: Path | None = None,
    compiler_override: Path | None = None,
    timeout: int = 30,
) -> tuple[bool, str | None, list[ScriptFinding]]:
    """Run optional 32-bit Clang syntax check, skipping gracefully if unavailable."""
    config = load_runtime_config(
        root=root,
        config_path=config_path,
        compiler_override=compiler_override,
    )
    compiler = config.compiler
    avz_inc = config.avz_dir / "inc"
    ext_dir = config.repo_root / "cpp" / "ext"

    if compiler is None or not compiler.is_file():
        return (
            False,
            "未检测到 32 位 Clang++ 编译器（可配置 config/local.toml）",
            [
                ScriptFinding(
                    level="P2",
                    rule="clang_skipped",
                    message="未检测到 32 位 Clang++ 编译器，已跳过语法编译检查。",
                )
            ],
        )
    if not (avz_inc / "avz.h").is_file():
        return (
            False,
            f"未找到 AvZ2 头文件目录（{avz_inc}）",
            [
                ScriptFinding(
                    level="P2",
                    rule="clang_skipped",
                    message="未找到 external/AsmVsZombies/inc/avz.h，已跳过语法编译检查。",
                )
            ],
        )

    env = os.environ.copy()
    if config.llvm_mingw_dir is not None:
        bin_dir = str(config.llvm_mingw_dir / "bin")
        existing = env.get("PATH", "")
        env["PATH"] = f"{bin_dir}{os.pathsep}{existing}" if existing else bin_dir

    temp_parent = _pick_ascii_temp_parent(config)
    use_staged = (not str(script_path).isascii()) and (temp_parent is not None)
    tmp_dir: tempfile.TemporaryDirectory[str] | None = None
    target_path = script_path
    try:
        if use_staged:
            tmp_dir = tempfile.TemporaryDirectory(dir=temp_parent, prefix="chk_")
            target_path = Path(tmp_dir.name) / "user_script.cpp"
            shutil.copyfile(script_path, target_path)

        cmd = [
            str(compiler),
            "-m32",
            "-std=c++20",
            "-fexperimental-library",
            "-fsyntax-only",
            "-Wall",
            "-Wextra",
            "-I",
            str(avz_inc),
            "-I",
            str(ext_dir),
            str(target_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return (
                False,
                str(exc),
                [
                    ScriptFinding(
                        level="P2",
                        rule="clang_skipped",
                        message=f"Clang 语法检查调用失败，已跳过：{exc}",
                    )
                ],
            )

        stderr_text = proc.stderr or ""
        findings = parse_clang_diagnostics(
            stderr_text,
            script_label=script_path.name,
            staged_path=target_path if use_staged else None,
            avz_inc_dir=avz_inc,
        )
        if proc.returncode != 0 and not any(f.level == "P0" for f in findings):
            snippet_lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
            detail = " | ".join(snippet_lines[:3]) or f"exit code {proc.returncode}"
            findings.append(
                ScriptFinding(
                    level="P0",
                    rule="clang_error",
                    message=f"Clang 语法检查失败（exit {proc.returncode}）：{detail}",
                )
            )
        return True, None, findings
    finally:
        if tmp_dir is not None:
            tmp_dir.cleanup()


def check_script_text(source: str, *, label: str = "<memory>") -> ScriptCheckReport:
    """Run the same offline rules on generated and on-disk scripts."""
    findings = sorted(run_static_checks(source), key=_finding_order)
    return ScriptCheckReport(label, tuple(findings))


def _finding_order(finding: ScriptFinding):
    return (SEVERITY_ORDER.get(finding.level, 9), finding.line or 0,
            finding.col or 0, finding.rule)


def check_script_file(
    script_path: Path,
    *,
    compile_check: bool = True,
    root: Path | None = None,
    config_path: Path | None = None,
    compiler_override: Path | None = None,
) -> ScriptCheckReport:
    """Check an AvZ2 C++20 strategy script on disk."""
    source = script_path.read_text(encoding="utf-8-sig")
    findings = run_static_checks(source)
    compile_checked = False
    compile_skipped_reason: str | None = None

    if compile_check:
        compile_checked, compile_skipped_reason, compile_findings = _run_clang_syntax_check(
            script_path,
            root=root,
            config_path=config_path,
            compiler_override=compiler_override,
        )
        findings.extend(compile_findings)
    else:
        compile_skipped_reason = "已通过 --no-compile 跳过"

    findings.sort(key=_finding_order)
    return ScriptCheckReport(
        script=str(script_path),
        findings=tuple(findings),
        compile_checked=compile_checked,
        compile_skipped_reason=compile_skipped_reason,
    )


def format_script_check_zh(report: ScriptCheckReport) -> str:
    """Format a ScriptCheckReport as concise plain Chinese text (zero Emoji, UTF-8 safe)."""
    status = "通过" if report.ok else "未通过"
    compile_state = (
        "已执行"
        if report.compile_checked
        else f"已跳过（{report.compile_skipped_reason or '不可用'}）"
    )
    lines = [
        f"[SCRIPT-CHECK] 脚本：{report.script}",
        f"[SUMMARY] 结果：{status} | P0={report.p0_count} P1={report.p1_count} P2={report.p2_count} | 32 位 Clang 语法检查：{compile_state}",
    ]
    if not report.findings:
        lines.append("[PASS] 未发现静态红线或编译错误。")
        return "\n".join(lines)

    for level in ("P0", "P1", "P2"):
        group = [f for f in report.findings if f.level == level]
        if not group:
            continue
        lines.append(f"[{level}] 共 {len(group)} 项：")
        for item in group:
            loc = ""
            if item.line is not None:
                loc = f"L{item.line}"
                if item.col is not None:
                    loc += f":{item.col}"
                loc += " "
            lines.append(f"  - {loc}[{item.rule}] {item.message}")
    if report.ok:
        lines.append("[PASS] 零 P0 错误；请核查上方 P1/P2 提示项。")
    else:
        lines.append("[FAIL] 存在 P0 阻断错误，请修复后重试。")
    return "\n".join(lines)
