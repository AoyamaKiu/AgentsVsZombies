"""End-to-end runtime orchestrator for decoupled AvZ2 harness sessions."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import threading
from contextlib import contextmanager
import subprocess
import sys
import tempfile
import time
from typing import Callable

from agents_vs_zombies.diagnostics import (
    DiagnosticFilterConfig, analyze_telemetry, format_battle_report_zh, format_hp_chunks_report_zh,
)
from agents_vs_zombies.diagnostics.analyzer import validate_compound_ops
from agents_vs_zombies.diagnostics.report import format_loss_reason_zh
from agents_vs_zombies.parser.lineup import SCENES, Lineup, parse_lineup
from agents_vs_zombies.runtime.builder import BuildArtifacts, build_session
from agents_vs_zombies.runtime.config import RuntimeConfig
from agents_vs_zombies.runtime.saves import (
    StageResult, get_scene_save_spec, stage_empty_save, stage_save_file, validate_save_file,
)
from agents_vs_zombies.runtime.workspace import archive_run, convert_incidents, validate_checkpoints


# Matches SEED_GATLINGPEA (40) through SEED_COBCANNON (47) in ConstEnums.h:
# https://github.com/ruslan831/PlantsVsZombies-decompilation/blob/master/ConstEnums.h#L1052-L1059
# 40 机枪, 41 双子, 42 忧郁, 43 香蒲, 44 冰瓜, 45 吸金, 46 地刺王, 47 玉米炮
PURPLE_CARD_PLANTS: frozenset[int] = frozenset(range(40, 48))


GAME_PROCESS_NAME = "popcapgame1.exe"
LAUNCHER_PROCESS_NAME = "PlantsVsZombies.exe"

_TH32CS_SNAPPROCESS = 0x00000002
_TH32CS_SNAPMODULE = 0x00000008
_TH32CS_SNAPMODULE32 = 0x00000010
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
_PROCESS_TERMINATE = 0x0001
_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_STILL_ACTIVE = 259
_GENERIC_WRITE = 0x40000000
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x80
_ERROR_ACCESS_DENIED = 5
_ERROR_BAD_LENGTH = 24
_ERROR_SHARING_VIOLATION = 32
_ERROR_LOCK_VIOLATION = 33
_SESSION_DLL_NAME = "run_session.dll"


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class _MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_ubyte)),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", wintypes.WCHAR * 256),
        ("szExePath", wintypes.WCHAR * 260),
    ]


def _get_kernel32():
    if sys.platform != "win32":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.Module32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MODULEENTRY32W)]
    k32.Module32FirstW.restype = wintypes.BOOL
    k32.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MODULEENTRY32W)]
    k32.Module32NextW.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return k32


def find_process_pids(image_name: str) -> list[int]:
    """Return matching Windows PIDs via Toolhelp32 snapshot (no tasklist subprocess)."""
    k32 = _get_kernel32()
    if k32 is None:
        return []
    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return []
    target = image_name.lower()
    pids: list[int] = []
    entry = _PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
    try:
        if k32.Process32FirstW(snap, ctypes.byref(entry)):
            while True:
                if entry.szExeFile.lower() == target:
                    pids.append(int(entry.th32ProcessID))
                if not k32.Process32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        k32.CloseHandle(snap)
    return pids


def is_file_locked(path: Path) -> bool:
    """Return True if an existing file cannot be opened for exclusive write on Windows."""
    if not path.is_file():
        return False
    if sys.platform != "win32":
        return False
    k32 = _get_kernel32()
    if k32 is None:
        return False
    handle = k32.CreateFileW(
        str(path),
        _GENERIC_WRITE,
        0,
        None,
        _OPEN_EXISTING,
        _FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle and handle != _INVALID_HANDLE_VALUE:
        k32.CloseHandle(handle)
        return False
    err = ctypes.get_last_error()
    return err in (_ERROR_SHARING_VIOLATION, _ERROR_LOCK_VIOLATION, _ERROR_ACCESS_DENIED)


def process_has_module(pid: int, module_path: Path) -> bool:
    """Return True if a Windows process (including 32-bit WOW64) has module_path loaded."""
    k32 = _get_kernel32()
    if k32 is None or pid <= 0:
        return False
    flags = _TH32CS_SNAPMODULE | _TH32CS_SNAPMODULE32
    snap = None
    for _ in range(3):
        snap = k32.CreateToolhelp32Snapshot(flags, int(pid))
        if snap and snap != _INVALID_HANDLE_VALUE:
            break
        if ctypes.get_last_error() != _ERROR_BAD_LENGTH:
            return False
        time.sleep(0.02)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return False

    target_norm = os.path.normcase(os.path.normpath(str(module_path)))
    target_name = module_path.name.lower()
    entry = _MODULEENTRY32W()
    entry.dwSize = ctypes.sizeof(_MODULEENTRY32W)
    try:
        if k32.Module32FirstW(snap, ctypes.byref(entry)):
            while True:
                mod_norm = os.path.normcase(os.path.normpath(entry.szExePath))
                if mod_norm == target_norm or entry.szModule.lower() == target_name:
                    return True
                if not k32.Module32NextW(snap, ctypes.byref(entry)):
                    break
    finally:
        k32.CloseHandle(snap)
    return False


def terminate_process(pid: int, timeout_sec: float = 3.0) -> bool:
    """Terminate a Windows process by PID and wait up to timeout_sec for exit."""
    k32 = _get_kernel32()
    if k32 is None or pid <= 0:
        return False
    handle = k32.OpenProcess(_PROCESS_TERMINATE | _SYNCHRONIZE, False, int(pid))
    if not handle:
        return False
    try:
        k32.TerminateProcess(handle, 1)
        wait_ms = max(0, int(timeout_sec * 1000))
        return k32.WaitForSingleObject(handle, wait_ms) == _WAIT_OBJECT_0
    finally:
        k32.CloseHandle(handle)


def release_stale_session_lock(
    session_dll_path: Path,
    *,
    timeout_sec: float = 3.0,
    poll_interval: float = 0.05,
    log: Callable[[str], None] = print,
) -> list[int]:
    """Terminate stale popcapgame1.exe instances holding run_session.dll and wait for unlock."""
    pids = find_process_pids(GAME_PROCESS_NAME)
    dll_locked = is_file_locked(session_dll_path)

    stale_pids: list[int] = []
    if pids:
        holding_pids = [pid for pid in pids if process_has_module(pid, session_dll_path)]
        stale_pids = holding_pids if holding_pids else (pids if dll_locked else [])

    terminated: list[int] = []
    for pid in stale_pids:
        log(
            f"[INFO] Closing stale {GAME_PROCESS_NAME} (pid={pid}) "
            f"holding {session_dll_path.name} before rebuild..."
        )
        if terminate_process(pid, timeout_sec=timeout_sec):
            terminated.append(pid)
        elif pid in find_process_pids(GAME_PROCESS_NAME):
            raise RuntimeError(
                f"Failed to terminate stale {GAME_PROCESS_NAME} (pid={pid}) "
                f"holding {session_dll_path.name}."
            )

    if terminated or dll_locked:
        deadline = time.monotonic() + timeout_sec
        while is_file_locked(session_dll_path):
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"Timed out waiting for {session_dll_path} to unlock after "
                    f"{timeout_sec:.1f}s."
                )
            time.sleep(poll_interval)
    return terminated


class ProcessWatcher:
    """Lightweight Win32 handle wrapper for sub-millisecond process exit detection."""

    def __init__(self, pid: int) -> None:
        self.pid = int(pid)
        self._k32 = _get_kernel32()
        self._handle = None
        self._last_exit_code: int | None = None
        if self._k32 is not None and self.pid > 0:
            handle = self._k32.OpenProcess(
                _SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION,
                False,
                self.pid,
            )
            if handle:
                self._handle = handle

    def is_alive(self) -> bool:
        if self._handle is None or self._k32 is None:
            return False
        res = self._k32.WaitForSingleObject(self._handle, 0)
        if res == _WAIT_TIMEOUT:
            return True
        self._capture_exit_code()
        return False

    def _capture_exit_code(self) -> None:
        if self._handle is None or self._k32 is None:
            return
        code = wintypes.DWORD(0)
        if self._k32.GetExitCodeProcess(self._handle, ctypes.byref(code)):
            self._last_exit_code = int(code.value)

    def exit_code(self) -> int | None:
        if self._last_exit_code is not None:
            return self._last_exit_code
        if self._handle is None or self._k32 is None:
            return None
        code = wintypes.DWORD(0)
        if self._k32.GetExitCodeProcess(self._handle, ctypes.byref(code)):
            val = int(code.value)
            if val != _STILL_ACTIVE:
                self._last_exit_code = val
                return val
        return None

    def close(self) -> None:
        if self._handle is not None and self._k32 is not None:
            self._k32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> ProcessWatcher:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


@dataclass(frozen=True)
class SessionOptions:
    """Parameters for a single decoupled runtime run."""

    script_path: Path
    lineup_input: str
    rounds: int = 3
    speed: float = 5.0
    initial_sun: int | None = 8000
    reset_card_cds_on_start: bool = True
    unlimited_sun: bool = False
    auto_collect: bool = True
    background_running: bool = True
    reset_lineup_each_round: bool = False
    reset_cobs_each_round: bool = False
    zombie_mode: str = "average"
    zombies: tuple[int, ...] = ()
    timeout_sec: float | None = None
    force_rebuild_base: bool = False
    stage_save: bool = True
    launch_if_needed: bool = True
    dry_run: bool = False
    capture_avz_logger: bool = True
    sampling_rules: dict | None = None
    workspace_dir: Path | None = None
    idle_timeout_sec: float | None = None
    fail_on_core_loss: bool = True
    fail_fast_add: tuple[tuple[int, int], ...] = ()
    fail_fast_remove: tuple[tuple[int, int], ...] = ()
    checkpoint_mode: str = "on_loss"
    checkpoint_window: int = 5
    resume_save: str | Path | None = None


@dataclass(frozen=True)
class SessionSummary:
    """Summary parsed from the harness telemetry JSONL stream."""

    config_path: Path
    telemetry_path: Path
    scene: str
    game_mode: int
    target_rounds: int
    rounds_completed: int
    result: str
    total_waves: int = 0
    total_flags: int = 0
    flags_before: int | None = None
    flags_after: int | None = None
    rounds_detail: tuple[dict, ...] = field(default_factory=tuple)
    events_count: int = 0
    timed_out: bool = False
    process_exited: bool = False
    exit_code: int | None = None
    dll_path: Path | None = None
    save_stage: StageResult | None = None
    report_path: Path | None = None
    interrupted: bool = False
    timeout_reason: str | None = None
    loss_reason: str | None = None
    loss_detail: dict | None = None
    checkpoints_dir: Path | None = None

    @property
    def ok(self) -> bool:
        return (
            not self.interrupted
            and not self.timed_out
            and not self.process_exited
            and self.result == "win"
            and self.rounds_completed >= self.target_rounds
        )


def _strip_optional_quotes(text: str) -> str:
    value = text.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        return value[1:-1]
    return value


def _lookup_preset_in_file(path: Path, name: str) -> str | None:
    if not path.is_file():
        return None
    target = name.strip()
    for raw_line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r'"(.+)"\s*:\s*(.+)', line)
        if not match:
            continue
        preset_name, code = match.group(1).strip(), _strip_optional_quotes(match.group(2))
        if preset_name == target:
            return code
    return None


def resolve_lineup(lineup_input: str, *, repo_root: Path | None = None) -> tuple[str, Lineup]:
    """Parse an RFC 1437 code, legacy lineup string, or named preset from setups.yml."""
    raw = lineup_input.strip()
    if not raw:
        raise ValueError("Empty lineup input")
    try:
        return raw, parse_lineup(raw)
    except ValueError:
        candidates: list[Path] = []
        if repo_root is not None:
            candidates.append(repo_root / "external" / "pvztoolkit" / "misc" / "setups.yml")
            candidates.append(repo_root / "external" / "pvztoolkit" / "misc" / "lineup.yml")
        for cand in candidates:
            found = _lookup_preset_in_file(cand, raw)
            if found:
                return found, parse_lineup(found)
        raise ValueError(
            f"Could not parse lineup code or find preset name {raw!r}."
        )


def serialize_lineup_cells(lineup: Lineup) -> list[dict]:
    """Serialize decoded Lineup cells into the flat 1-based list consumed by cpp/harness."""
    cells: list[dict] = []
    for r, c, cell in lineup.items():
        has_any = (
            cell.base != "none"
            or cell.plant is not None
            or cell.pumpkin
            or cell.coffee
            or cell.ladder
        )
        if not has_any:
            continue
        cells.append(
            {
                "row": r,
                "col": c,
                "base": cell.base,
                "base_im": bool(cell.base_im),
                "plant": None if cell.plant is None else int(cell.plant),
                "imitater": bool(cell.plant_im),
                "wake": bool(cell.plant_awake),
                "pumpkin": bool(cell.pumpkin),
                "pumpkin_im": bool(cell.pumpkin_im),
                "coffee": bool(cell.coffee),
                "coffee_im": bool(cell.coffee_im),
                "ladder": bool(cell.ladder),
                "grave": cell.base == "grave",
            }
        )
    return cells


def default_fallback_config_path() -> Path:
    """Return %TEMP%\\agent_pvz\\run_config.json checked by cpp/harness when env var is absent."""
    temp_dir = os.environ.get("TEMP") or os.environ.get("TMP")
    base = Path(temp_dir) if temp_dir else Path("C:/Temp")
    return base / "agent_pvz" / "run_config.json"


def build_run_config(
    lineup: Lineup,
    options: SessionOptions,
    *,
    telemetry_path: Path,
) -> dict:
    """Build the run_config.json payload matching cpp/harness schema."""
    spec = get_scene_save_spec(lineup.scene)
    if options.rounds < 1:
        raise ValueError(f"rounds must be >= 1, got {options.rounds}")
    if not math.isfinite(options.speed) or options.speed <= 0:
        raise ValueError(f"speed must be > 0, got {options.speed}")
    if options.initial_sun is not None and type(options.initial_sun) is not int:
        raise ValueError(f"initial_sun must be an integer or None, got {options.initial_sun!r}")
    initial_sun_val = None if (options.initial_sun is None or options.initial_sun < 0) else int(options.initial_sun)
    if options.zombie_mode not in ("average", "internal"):
        raise ValueError(f"zombie_mode must be 'average' or 'internal', got {options.zombie_mode!r}")
    validate_checkpoints(options.checkpoint_mode, options.checkpoint_window)
    checkpoints_dir = ""
    if options.checkpoint_mode != "off" and options.checkpoint_window:
        checkpoints_dir = (telemetry_path.parent / "checkpoints").as_posix()
        if not checkpoints_dir.isascii():
            raise ValueError("checkpoints_dir must be an ASCII path")
    if options.resume_save is not None:
        if not options.stage_save:
            raise ValueError("resume_save requires stage_save=true (remove --no-stage-save)")
        validate_save_file(options.resume_save)
    rules = dict(options.sampling_rules or {})
    validate_compound_ops(rules.get("compound_ops", ()))
    if "diagnostics" in rules:
        DiagnosticFilterConfig.from_dict(rules["diagnostics"])
    if not isinstance(rules.get("incidents_dir", ""), str) or not rules.get("incidents_dir", "").isascii():
        raise ValueError("sampling_rules.incidents_dir must be an ASCII path")
    for key in ("max_incidents", "merge_window_cs", "damage_merge_window_cs"):
        if key in rules and (type(rules[key]) is not int or rules[key] < 0):
            raise ValueError(f"sampling_rules.{key} must be a non-negative integer")
    if rules.get("damage_merge_window_cs", 0) > 2**31 - 1:
        raise ValueError("sampling_rules.damage_merge_window_cs exceeds C++ int range")
    if rules.get("capture_incidents") and not rules.get("incidents_dir"):
        rules = dict(rules, incidents_dir=(telemetry_path.parent / "incidents").as_posix())
    fail_fast_cells = resolve_fail_fast_cells(
        lineup,
        add_cells=options.fail_fast_add,
        remove_cells=options.fail_fast_remove,
    )
    return {
        "capture_avz_logger": options.capture_avz_logger,
        "sampling_rules": rules,
        "game_mode": spec.game_mode,
        "scene": SCENES.index(lineup.scene),
        "target_rounds": int(options.rounds),
        "checkpoint_mode": options.checkpoint_mode,
        "checkpoint_window": options.checkpoint_window,
        "checkpoints_dir": checkpoints_dir,
        "resume_save_mode": options.resume_save is not None,
        "game_speed": float(options.speed),
        "initial_sun": initial_sun_val,
        "reset_card_cds_on_start": bool(options.reset_card_cds_on_start),
        "unlimited_sun": bool(options.unlimited_sun),
        "auto_collect": bool(options.auto_collect),
        "background_running": bool(options.background_running),
        "reset_lineup_each_round": bool(options.reset_lineup_each_round),
        "reset_cobs_each_round": bool(options.reset_cobs_each_round),
        "zombie_mode": options.zombie_mode,
        "zombies": [int(z) for z in options.zombies],
        "fail_on_core_loss": bool(options.fail_on_core_loss),
        "fail_fast_cells": fail_fast_cells,
        "telemetry_path": telemetry_path.as_posix(),
        "lineup_cells": serialize_lineup_cells(lineup),
    }


def _parse_cell_token(token: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d+)-(\d+)", token.strip())
    if not match:
        raise ValueError(f"Invalid cell coordinate {token!r}; expected R-C (1-based)")
    row, col = int(match.group(1)), int(match.group(2))
    if row < 1 or col < 1:
        raise ValueError(f"Cell coordinate must be 1-based positive: {token!r}")
    return row, col


def parse_cells_arg(raw) -> tuple[tuple[int, int], ...]:
    """Parse 1-based cell coordinates from '2-3,6-3' or [[2, 3], '6-3']."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return ()
        tokens = [tok for tok in re.split(r"[,\s;]+", text) if tok]
        return tuple(_parse_cell_token(tok) for tok in tokens)
    if isinstance(raw, (list, tuple)):
        cells: list[tuple[int, int]] = []
        for item in raw:
            if isinstance(item, str):
                cells.append(_parse_cell_token(item))
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                row, col = item
                if type(row) is not int or type(col) is not int:
                    raise ValueError(f"Cell coordinate must contain integers: {item!r}")
                if row < 1 or col < 1:
                    raise ValueError(f"Cell coordinate must be 1-based positive: {item!r}")
                cells.append((row, col))
            else:
                raise ValueError(f"Invalid cell coordinate entry: {item!r}")
        return tuple(cells)
    raise ValueError(f"Expected cell coordinate string or list, got {type(raw).__name__}")


def resolve_fail_fast_cells(
    lineup: Lineup,
    add_cells: tuple[tuple[int, int], ...] | list = (),
    remove_cells: tuple[tuple[int, int], ...] | list = (),
) -> list[list[int]]:
    """Resolve 1-based fail-fast cells from purple-card main plants plus add/remove overrides."""
    def _normalize(cell: tuple[int, int]) -> tuple[int, int]:
        row, col = cell
        if type(row) is not int or type(col) is not int:
            raise ValueError(f"Cell coordinate must contain integers: {cell!r}")
        if not (1 <= row <= lineup.rows and 1 <= col <= 9):
            raise ValueError(
                f"Cell coordinate ({row}, {col}) outside {lineup.scene} board (1..{lineup.rows}, 1..9)"
            )
        anchor = lineup.cob_anchor(row, col)
        return anchor if anchor is not None else (row, col)

    cells: set[tuple[int, int]] = {
        (row, col)
        for row, col, cell in lineup.items()
        if cell.plant in PURPLE_CARD_PLANTS
    }
    for item in add_cells:
        cells.add(_normalize(item))
    for item in remove_cells:
        cells.discard(_normalize(item))
    return [[row, col] for row, col in sorted(cells)]


def parse_zombies_arg(raw: str | None) -> tuple[int, ...]:
    """Parse optional comma/space-separated zombie type IDs (0..32)."""
    if not raw or not raw.strip():
        return ()
    tokens = [tok for tok in re.split(r"[,\s]+", raw.strip()) if tok]
    values: list[int] = []
    for tok in tokens:
        val = int(tok)
        if not (0 <= val <= 32):
            raise ValueError(f"Zombie ID out of range (0..32): {val}")
        values.append(val)
    return tuple(values)


def is_process_running(image_name: str) -> bool:
    """Check whether a Windows process image name is currently active."""
    return bool(find_process_pids(image_name))


def ensure_game_process(
    config: RuntimeConfig,
    *,
    run_config_path: Path | None = None,
    wait_timeout: float = 30.0,
    poll_interval: float = 0.2,
    log: Callable[[str], None] = print,
) -> tuple[int, bool]:
    """Ensure popcapgame1.exe is running; returns (pid, newly_launched)."""
    existing = find_process_pids(GAME_PROCESS_NAME)
    if existing:
        pid = existing[0]
        log(f"[RUN] {GAME_PROCESS_NAME} already running (pid={pid}); reusing process.")
        return pid, False

    launcher = config.game_launcher
    if launcher is None or not launcher.is_file():
        raise FileNotFoundError(f"Game launcher not found: {launcher}")
    if " " in str(launcher.parent):
        raise ValueError(f"game_dir must not contain spaces: {launcher.parent}")

    env = os.environ.copy()
    if run_config_path is not None:
        env["AGENT_PVZ_RUN_CONFIG"] = str(run_config_path)

    log(f"[RUN] Launching {launcher} ...")
    subprocess.Popen([str(launcher)], cwd=str(launcher.parent), env=env)
    deadline = time.monotonic() + wait_timeout
    while time.monotonic() < deadline:
        pids = find_process_pids(GAME_PROCESS_NAME)
        if pids:
            pid = pids[0]
            log(f"[RUN] {GAME_PROCESS_NAME} detected (pid={pid}).")
            return pid, True
        time.sleep(poll_interval)
    raise TimeoutError(
        f"Timed out after {wait_timeout:.0f}s waiting for {GAME_PROCESS_NAME} to start."
    )


def inject_session_dll(
    injector_exe: Path,
    dll_path: Path,
    run_config_path: Path,
    *,
    pid: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Invoke the 32-bit injector executable with AGENT_PVZ_RUN_CONFIG set."""
    env = os.environ.copy()
    env["AGENT_PVZ_RUN_CONFIG"] = str(run_config_path)
    cmd = [str(injector_exe), str(dll_path)]
    if pid is not None:
        cmd.append(str(int(pid)))
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def _drain_telemetry(
    telemetry_path: Path,
    offset: int,
    partial: str,
    raw_lines: list[str],
    round_ends: list[dict],
    *,
    flush_partial: bool = False,
    on_event: Callable[[dict], None] | None = None,
) -> tuple[int, str, dict | None]:
    session_end: dict | None = None
    if not telemetry_path.is_file():
        return offset, partial, session_end

    with telemetry_path.open("r", encoding="utf-8", errors="replace") as fh:
        fh.seek(offset)
        chunk = fh.read()
        offset = fh.tell()

    data = partial + chunk
    partial = ""
    if not data:
        return offset, partial, session_end

    parts = data.splitlines(keepends=True)
    for part in parts:
        if not flush_partial and not part.endswith(("\n", "\r")):
            partial = part
            continue
        stripped = part.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        raw_lines.append(stripped)
        if on_event is not None:
            on_event(event)
        ev_type = event.get("event") or event.get("type")
        if ev_type == "round_end":
            round_ends.append(event)
        elif ev_type == "session_end":
            session_end = event
    return offset, partial, session_end


def resolve_timeouts(rounds: int, speed: float, timeout_sec: float | None,
                     idle_timeout_sec: float | None) -> tuple[float | None, float | None]:
    """Resolve wall-clock budgets for the telemetry phase. Zero disables a budget."""
    if rounds < 1 or not math.isfinite(speed) or speed <= 0:
        raise ValueError("Expected positive rounds and speed")
    for value in (timeout_sec, idle_timeout_sec):
        if value is not None and (not math.isfinite(value) or value < 0):
            raise ValueError("Timeouts must be finite and non-negative")
    if timeout_sec is None:
        timeout_sec = max(300.0, 60.0 + rounds * (900.0 / speed + 45.0))
    if idle_timeout_sec is None:
        idle_timeout_sec = max(180.0, 180.0 / min(speed, 1.0))
    return timeout_sec or None, idle_timeout_sec or None


@contextmanager
def _interrupt_signals():
    def interrupt(signum, frame):
        raise KeyboardInterrupt

    previous = {}
    try:
        if threading.current_thread() is threading.main_thread():
            for name in ("SIGTERM", "SIGBREAK"):
                if hasattr(signal, name):
                    sig = getattr(signal, name)
                    previous[sig] = signal.signal(sig, interrupt)
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


@dataclass
class _WatchStatus:
    # Preserve the public six-element watch result for existing callers.
    interrupted: bool = False
    timeout_reason: str | None = None
    loss_reason: str | None = None
    loss_detail: dict | None = None


def _interrupted_records(path: Path):
    # A callback may interrupt halfway through a batch, before the offset advances.
    lines, rounds = [], []
    _drain_telemetry(path, 0, "", lines, rounds, flush_partial=True)
    return rounds, None, len(lines), False, False, None


def watch_telemetry(
    telemetry_path: Path,
    *,
    target_rounds: int,
    timeout_sec: float | None,
    poll_interval: float = 0.2,
    on_event: Callable[[dict], None] | None = None,
    process_watcher: ProcessWatcher | None = None,
    is_alive_fn: Callable[[], bool] | None = None,
    exit_code_fn: Callable[[], int | None] | None = None,
    idle_timeout_sec: float | None = None,
    status: _WatchStatus | None = None,
) -> tuple[list[dict], dict | None, int, bool, bool, int | None]:
    """Tail telemetry JSONL until session_end, game process exit, or timeout."""
    status = status or _WatchStatus()
    started = last_activity = time.monotonic()
    offset = 0
    partial = ""
    raw_lines: list[str] = []
    round_ends: list[dict] = []

    alive_check = is_alive_fn if is_alive_fn is not None else (
        process_watcher.is_alive if process_watcher is not None else None
    )
    code_check = exit_code_fn if exit_code_fn is not None else (
        process_watcher.exit_code if process_watcher is not None else None
    )

    try:
        with _interrupt_signals():
            while True:
                previous_count = len(raw_lines)
                offset, partial, session_end = _drain_telemetry(
                    telemetry_path, offset, partial, raw_lines, round_ends, on_event=on_event)
                if session_end is not None:
                    return round_ends, session_end, len(raw_lines), False, False, None

                now = time.monotonic()
                if len(raw_lines) != previous_count:
                    last_activity = now
                exited = alive_check is not None and not alive_check()
                total = bool(timeout_sec) and now - started >= timeout_sec
                idle = bool(idle_timeout_sec) and now - last_activity >= idle_timeout_sec
                if exited or total or idle:
                    offset, partial, session_end = _drain_telemetry(
                        telemetry_path, offset, partial, raw_lines, round_ends,
                        flush_partial=True, on_event=on_event)
                    if session_end is not None:
                        return round_ends, session_end, len(raw_lines), False, False, None
                    if exited:
                        code = code_check() if code_check is not None else None
                        return round_ends, None, len(raw_lines), False, True, code
                    if not total and len(raw_lines) != previous_count:
                        last_activity = time.monotonic()
                        continue
                    status.timeout_reason = ("会话总时长超时" if total else
                                             f"连续 {idle_timeout_sec:g} 秒未收到新遥测事件，疑似卡死")
                    return round_ends, None, len(raw_lines), True, False, None
                time.sleep(poll_interval)
    except KeyboardInterrupt:
        status.interrupted = True
        return _interrupted_records(telemetry_path)


def _format_event_line(event: dict) -> str:
    ev_type = event.get("event") or event.get("type") or "event"
    parts = [f"[TELEM] {ev_type}"]
    for key in (
        "round",
        "round_index",
        "wave",
        "result",
        "loss_reason",
        "waves_completed",
        "flags_completed",
        "rounds_completed",
        "total_waves",
        "total_flags",
        "flags_before",
        "flags_after",
        "game_clock",
        "cobs_ready",
        "cob_count",
        "cobs_reset_executed",
        "cobs_reset",
        "cobs_reset_skipped",
        "cobs_reset_reason",
    ):
        if key in event:
            parts.append(f"{key}={event[key]}")
    return " ".join(parts)


def format_session_summary(summary: SessionSummary) -> str:
    """Render a plain-text session summary with zero Emoji."""
    lines = [
        f"[SUMMARY] scene={summary.scene} game_mode={summary.game_mode} "
        f"rounds={summary.rounds_completed}/{summary.target_rounds} "
        f"waves={summary.total_waves} flags={summary.total_flags} "
        f"result={summary.result} events={summary.events_count}",
        f"[SUMMARY] config={summary.config_path}",
        f"[SUMMARY] telemetry={summary.telemetry_path}",
    ]
    if summary.flags_before is not None or summary.flags_after is not None:
        lines.append(f"[SUMMARY] flags_before={summary.flags_before} flags_after={summary.flags_after}")
    if summary.dll_path is not None:
        lines.append(f"[SUMMARY] dll={summary.dll_path}")
    if summary.checkpoints_dir is not None:
        lines.append(f"[SUMMARY] checkpoints={summary.checkpoints_dir}")
    for idx, rnd in enumerate(summary.rounds_detail, 1):
        lines.append(
            f"  - round {rnd.get('round_index', idx)}: "
            f"result={rnd.get('result', '?')} "
            f"waves={rnd.get('waves_completed', '?')} "
            f"flags={rnd.get('flags_completed', '?')} "
            f"clock={rnd.get('game_clock', '?')}"
        )
    if summary.process_exited:
        code_text = "unknown" if summary.exit_code is None else str(summary.exit_code)
        lines.append(
            f"[FAIL] aborted: game process exited unexpectedly (exit_code={code_text})"
        )
    elif summary.timed_out:
        lines.append("[FAIL] " + (summary.timeout_reason or "Timed out waiting for session_end."))
    elif summary.interrupted:
        lines.append("[FAIL] 会话被中断，已归档中断前的完整记录")
    elif summary.ok:
        lines.append("[PASS] Session completed cleanly.")
    else:
        lines.append(f"[FAIL] Session ended with result={summary.result}.")
        loss_line = format_loss_reason_zh(summary.loss_reason, summary.loss_detail)
        if summary.result == "loss" and loss_line:
            lines.append(f"[FAIL] {loss_line}")
    return "\n".join(lines)


def _write_run_config_files(run_config_path: Path, payload_text: str) -> Path | None:
    """Write run_config.json to both session dir and %TEMP%\\agent_pvz\\run_config.json fallback."""
    run_config_path.write_text(payload_text, encoding="ascii")
    fallback_path = default_fallback_config_path()
    if fallback_path.resolve() != run_config_path.resolve() and str(fallback_path).isascii():
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        fallback_path.write_text(payload_text, encoding="ascii")
        return fallback_path
    return None


def run_session(
    config: RuntimeConfig,
    options: SessionOptions,
    *,
    log: Callable[[str], None] = print,
) -> SessionSummary:
    """Execute the full build -> save stage -> launch -> inject -> watch lifecycle."""
    lineup_code, lineup = resolve_lineup(options.lineup_input, repo_root=config.repo_root)
    spec = get_scene_save_spec(lineup.scene)

    run_dir = config.build_dir / "session"
    if not str(run_dir).isascii():
        raise ValueError(f"Session directory must be ASCII-only: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=True)

    run_config_path = run_dir / "run_config.json"
    telemetry_path = run_dir / "telemetry.jsonl"
    total, idle = resolve_timeouts(options.rounds, options.speed, options.timeout_sec, options.idle_timeout_sec)
    options = replace(options, timeout_sec=total, idle_timeout_sec=idle)
    payload = build_run_config(lineup, options, telemetry_path=telemetry_path)
    if payload["resume_save_mode"]:
        conflicts = [key for key in ("reset_cobs_each_round", "reset_lineup_each_round") if payload[key]]
        if conflicts:
            log(f"[WARN] --resume-save protects all rounds. Ignoring {', '.join(conflicts)} for this session.")
    rules = payload["sampling_rules"]
    incidents = None
    if not options.dry_run and rules.get("capture_incidents"):
        # Isolate identical incident filenames across sessions, including after a crash.
        base = Path(rules["incidents_dir"]).resolve()
        if not str(base).isascii():
            raise ValueError("The resolved incidents directory must be ASCII-only")
        base.mkdir(parents=True, exist_ok=True)
        incidents = Path(tempfile.mkdtemp(prefix="run_", dir=base))
        rules["incidents_dir"] = incidents.as_posix()
    checkpoints = None
    if not options.dry_run and payload["checkpoints_dir"]:
        # Preserve an ASCII Windows short path even when its long form contains Unicode.
        base = Path(payload["checkpoints_dir"]).absolute()
        if not str(base).isascii():
            raise ValueError("The resolved checkpoints directory must be ASCII-only")
        base.mkdir(parents=True, exist_ok=True)
        checkpoints = Path(tempfile.mkdtemp(prefix="run_", dir=base))
        payload["checkpoints_dir"] = checkpoints.as_posix()
    payload_text = json.dumps(payload, indent=2, ensure_ascii=True)
    fallback_path = _write_run_config_files(run_config_path, payload_text)
    fb_note = f" (synced fallback: {fallback_path})" if fallback_path else ""
    log(
        f"[RUN] Wrote {run_config_path}{fb_note} "
        f"(scene={lineup.scene}, game_mode={spec.game_mode}, cells={len(payload['lineup_cells'])})"
    )

    if options.dry_run:
        return SessionSummary(
            config_path=run_config_path,
            telemetry_path=telemetry_path,
            scene=lineup.scene,
            game_mode=spec.game_mode,
            target_rounds=options.rounds,
            rounds_completed=0,
            result="dry_run",
        )

    try:
        telemetry_path.unlink(missing_ok=True)
        with _interrupt_signals():
            summary = _execute_session(config, options, lineup, run_config_path, telemetry_path, log)
    except KeyboardInterrupt:
        ends, _, count, *_ = _interrupted_records(telemetry_path)
        summary = SessionSummary(run_config_path, telemetry_path, lineup.scene, spec.game_mode,
                                 options.rounds, len(ends), "aborted", rounds_detail=tuple(ends),
                                 events_count=count, interrupted=True)
    except Exception:
        if checkpoints and not any(checkpoints.iterdir()):
            checkpoints.rmdir()
        raise
    if not telemetry_path.exists():
        # The process can exit before the first harness write.
        telemetry_path.touch()
    report = analyze_telemetry(telemetry_path, lineup, compound_ops=rules.get("compound_ops", ()),
                               fallback_result=summary.result)
    if summary.interrupted:
        report.session["result"] = "aborted"
        report.warnings.append("会话被中断，已归档中断前的完整记录")
    if summary.timeout_reason:
        report.warnings.append(summary.timeout_reason)
    if summary.process_exited:
        report.warnings.append(f"游戏进程异常退出，退出码 {summary.exit_code}")
    if not summary.events_count:
        report.warnings.append("未收到完整遥测事件")
    text = format_battle_report_zh(report)
    lost = (summary.result == "loss" or bool(summary.loss_reason) or report.session.get("result") == "loss"
            or any(r.get("result") == "loss" for r in (*summary.rounds_detail, *report.rounds)))
    if checkpoints and ((options.checkpoint_mode == "on_loss" and not lost)
                        or not any(checkpoints.glob("*.dat"))):
        shutil.rmtree(checkpoints)
        checkpoints = None
    archived_checkpoints = None
    if options.workspace_dir is not None or checkpoints:
        # Standalone snapshots also need a unique archive so a later run can resume them.
        resume_args = ()
        if checkpoints:
            if options.workspace_dir:
                resume_args += ("--workspace", str(options.workspace_dir.resolve()))
            if config.config_file:
                resume_args += ("--config", str(config.config_file.resolve()))
            resume_args += ("--script", str(Path(options.script_path).resolve()), "--lineup", lineup_code,
                            "--rounds", str(options.rounds), "--stage-save")
        archive = archive_run(options.workspace_dir or run_dir, run_config_path, telemetry_path, text,
                              incidents, hp_chunks_text=format_hp_chunks_report_zh(report),
                              checkpoints_dir=checkpoints, resume_args=resume_args)
        if checkpoints:
            archived_checkpoints = archive / "checkpoints"
        report_path = archive / "battle_report.md"
        text = report_path.read_text(encoding="utf-8")
        if options.workspace_dir is None:
            # Keep the standalone latest report usable alongside the immutable archive.
            prefix = archive.relative_to(run_dir).as_posix()
            latest = text.replace("`checkpoints/", f"`{prefix}/checkpoints/")
            latest = latest.replace("事故截图 incidents/", f"事故截图 {prefix}/incidents/")
            (run_dir / "battle_report.md").write_text(latest, encoding="utf-8")
    else:
        if incidents:
            text = convert_incidents(incidents, incidents, text)
        report_path = run_dir / "battle_report.md"
        report_path.write_text(text, encoding="utf-8")
    log(text)
    log(f"[RUN] {report_path}")
    return replace(summary, report_path=report_path, checkpoints_dir=archived_checkpoints)


def _execute_session(config: RuntimeConfig, options: SessionOptions, lineup: Lineup,
                     run_config_path: Path, telemetry_path: Path,
                     log: Callable[[str], None]) -> SessionSummary:
    run_dir = run_config_path.parent
    spec = get_scene_save_spec(lineup.scene)

    session_dll_path = run_dir / _SESSION_DLL_NAME
    release_stale_session_lock(session_dll_path, log=log)

    save_stage: StageResult | None = None
    if options.stage_save:
        if config.userdata_dir is None:
            raise ValueError("userdata_dir is not configured (%PROGRAMDATA% missing).")
        if is_process_running(GAME_PROCESS_NAME):
            log(
                f"[WARN] {GAME_PROCESS_NAME} is already running while staging a save; "
                "ensure the game is on the main menu so it reads the staged save on level entry."
            )
        if options.resume_save is not None:
            save_stage = stage_save_file(Path(options.resume_save), lineup.scene, config.userdata_dir)
        else:
            save_stage = stage_empty_save(lineup.scene, config.saves_dir, config.userdata_dir)
        bak_note = f" (cold backup created: {save_stage.backup_path})" if save_stage.backup_created else ""
        log(f"[RUN] Staged {save_stage.source_path.name} -> {save_stage.target_path}{bak_note}")

    artifacts: BuildArtifacts = build_session(
        config,
        options.script_path,
        force_base=options.force_rebuild_base,
    )
    log(f"[RUN] Built {artifacts.session_dll} (rebuilt: {', '.join(artifacts.rebuilt)})")

    if options.launch_if_needed:
        game_pid, newly_launched = ensure_game_process(
            config,
            run_config_path=run_config_path,
            log=log,
        )
    else:
        pids = find_process_pids(GAME_PROCESS_NAME)
        if not pids:
            raise RuntimeError(f"{GAME_PROCESS_NAME} is not running and launch_if_needed is disabled.")
        game_pid, newly_launched = pids[0], False

    with ProcessWatcher(game_pid) as watcher:
        log(f"[RUN] Injecting {artifacts.session_dll} into pid={game_pid} via {artifacts.injector_exe} ...")
        inj_deadline = time.monotonic() + (15.0 if newly_launched else 0.0)
        inj_proc = inject_session_dll(
            artifacts.injector_exe,
            artifacts.session_dll,
            run_config_path,
            pid=game_pid,
        )
        # On cold launch popcapgame1.exe may need time to finish LawnApp/HWND/loader init (exit 4/11).
        while inj_proc.returncode in (4, 11) and newly_launched and time.monotonic() < inj_deadline:
            if not watcher.is_alive():
                break
            time.sleep(0.2)
            inj_proc = inject_session_dll(
                artifacts.injector_exe,
                artifacts.session_dll,
                run_config_path,
                pid=game_pid,
            )

        if inj_proc.stdout.strip():
            log(f"[INJ] {inj_proc.stdout.strip()}")
        if inj_proc.returncode != 0:
            if not watcher.is_alive():
                exit_code = watcher.exit_code()
                code_text = "unknown" if exit_code is None else str(exit_code)
                log(f"[FAIL] aborted: game process exited unexpectedly (exit_code={code_text})")
                return SessionSummary(
                    config_path=run_config_path,
                    telemetry_path=telemetry_path,
                    scene=lineup.scene,
                    game_mode=spec.game_mode,
                    target_rounds=options.rounds,
                    rounds_completed=0,
                    result="aborted",
                    process_exited=True,
                    exit_code=exit_code,
                    dll_path=artifacts.session_dll,
                    save_stage=save_stage,
                )
            err = inj_proc.stderr.strip() or f"exit {inj_proc.returncode}"
            raise RuntimeError(f"DLL injection failed: {err}")

        status = _WatchStatus()
        round_ends, session_end, event_count, timed_out, process_exited, exit_code = watch_telemetry(
            telemetry_path,
            target_rounds=options.rounds,
            timeout_sec=options.timeout_sec,
            idle_timeout_sec=options.idle_timeout_sec,
            status=status,
            poll_interval=0.2,
            on_event=lambda ev: log(_format_event_line(ev)),
            process_watcher=watcher,
        )

    total_waves = 0
    total_flags = 0
    flags_before: int | None = None
    flags_after: int | None = None
    loss_reason: str | None = None
    loss_detail: dict | None = None
    if session_end is not None:
        result = str(session_end.get("result", "unknown"))
        completed = int(
            session_end.get("rounds_completed", session_end.get("completed_rounds", len(round_ends)))
        )
        total_waves = int(session_end.get("total_waves", 0))
        total_flags = int(session_end.get("total_flags", 0))
        flags_before = session_end.get("flags_before")
        flags_after = session_end.get("flags_after")
        loss_reason = session_end.get("loss_reason")
        loss_detail = session_end.get("loss_detail")
    elif status.interrupted or process_exited:
        result = "aborted"
        completed = len(round_ends)
    elif timed_out:
        result = "timeout"
        completed = len(round_ends)
    else:
        result = str(round_ends[-1].get("result", "unknown")) if round_ends else "unknown"
        completed = len(round_ends)

    if loss_reason is None:
        for rnd in reversed(round_ends):
            if rnd.get("loss_reason"):
                loss_reason = rnd.get("loss_reason")
                if loss_detail is None and rnd.get("loss_detail") is not None:
                    loss_detail = rnd.get("loss_detail")
                break

    return SessionSummary(
        config_path=run_config_path,
        telemetry_path=telemetry_path,
        scene=lineup.scene,
        game_mode=spec.game_mode,
        target_rounds=options.rounds,
        rounds_completed=completed,
        result=result,
        total_waves=total_waves,
        total_flags=total_flags,
        flags_before=flags_before,
        flags_after=flags_after,
        rounds_detail=tuple(round_ends),
        events_count=event_count,
        timed_out=timed_out,
        interrupted=status.interrupted,
        timeout_reason=status.timeout_reason,
        process_exited=process_exited,
        exit_code=exit_code,
        dll_path=artifacts.session_dll,
        save_stage=save_stage,
        loss_reason=loss_reason,
        loss_detail=loss_detail,
    )
