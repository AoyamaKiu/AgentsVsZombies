"""Runtime configuration loader and 32-bit toolchain doctor checks."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from agents_vs_zombies.parser.corpus import find_repo_root


DEFAULT_LOCAL_CONFIG_REL = Path("config") / "local.toml"
EXAMPLE_CONFIG_REL = Path("config") / "local.example.toml"
DEFAULT_AVZ_REL = Path("external") / "AsmVsZombies"
DEFAULT_HARNESS_REL = Path("cpp") / "harness"
DEFAULT_INJECTOR_REL = Path("cpp") / "injector"
DEFAULT_SAVES_REL = Path("data") / "saves"
EXPECTED_SAVE_FILES = (
    "DE_2022f_8000sun_empty.dat",
    "NE_2022f_8000sun_empty.dat",
    "PE_2022f_8000sun_empty.dat",
    "FE_2022f_8000sun_empty.dat",
    "RE_2022f_8000sun_empty.dat",
    "ME_2022f_8000sun_empty.dat",
)


def _is_ascii_path(path: Path) -> bool:
    return str(path).isascii()


def _default_build_dir() -> Path:
    """Choose an ASCII-only temp/cache build directory outside the repo."""
    candidates: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / "agent_pvz" / "build")
    temp_dir = os.environ.get("TEMP") or os.environ.get("TMP")
    if temp_dir:
        candidates.append(Path(temp_dir) / "agent_pvz_build")
    candidates.append(Path(tempfile.gettempdir()) / "agent_pvz_build")
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        candidates.append(Path(program_data) / "agent_pvz" / "build")
    for cand in candidates:
        if _is_ascii_path(cand):
            return cand
    return candidates[0]


def _default_userdata_dir() -> Path | None:
    program_data = os.environ.get("PROGRAMDATA") or os.environ.get("ProgramData")
    if not program_data:
        return None
    return Path(program_data) / "PopCap Games" / "PlantsVsZombies" / "userdata"


@dataclass(frozen=True)
class RuntimeConfig:
    """Resolved local runtime paths and toolchain binaries."""

    repo_root: Path
    config_file: Path | None
    game_dir: Path | None
    llvm_mingw_dir: Path | None
    compiler: Path | None
    archiver: Path | None
    userdata_dir: Path | None
    build_dir: Path
    avz_dir: Path
    harness_dir: Path
    injector_dir: Path
    saves_dir: Path

    @property
    def game_launcher(self) -> Path | None:
        if self.game_dir is None:
            return None
        for name in ("PlantsVsZombies.exe", "popcapgame1.exe"):
            candidate = self.game_dir / name
            if candidate.is_file():
                return candidate
        return self.game_dir / "PlantsVsZombies.exe"


@dataclass(frozen=True)
class DoctorCheck:
    """Single environment validation result."""

    name: str
    ok: bool
    detail: str
    required: bool = True


@dataclass(frozen=True)
class DoctorReport:
    """Aggregated doctor diagnostics."""

    checks: tuple[DoctorCheck, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return all(item.ok or not item.required for item in self.checks)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "checks": [
                {
                    "name": item.name,
                    "ok": item.ok,
                    "required": item.required,
                    "detail": item.detail,
                }
                for item in self.checks
            ],
        }


def _read_toml_paths(config_file: Path) -> dict[str, str]:
    with config_file.open("rb") as fh:
        raw = tomllib.load(fh)
    section = raw.get("paths", {})
    if not isinstance(section, dict):
        raise ValueError(f"Expected [paths] table in {config_file}")
    out: dict[str, str] = {}
    for key, value in section.items():
        if value is not None:
            text = str(value).strip()
            if text:
                out[key] = text
    return out


def _pick_tool(llvm_mingw_dir: Path | None, names: tuple[str, ...]) -> Path | None:
    if llvm_mingw_dir is not None:
        bin_dir = llvm_mingw_dir / "bin"
        for name in names:
            cand = bin_dir / name
            if cand.is_file():
                return cand
    for name in names:
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def _get_env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return None


def load_runtime_config(
    root: Path | None = None,
    *,
    config_path: Path | None = None,
    compiler_override: Path | None = None,
) -> RuntimeConfig:
    """Load runtime config from config/local.toml with AVZ_AGENT_* / AGENT_PVZ_* env overrides."""
    repo_root = find_repo_root(root)
    cfg_file = Path(config_path) if config_path else (repo_root / DEFAULT_LOCAL_CONFIG_REL)
    toml_paths: dict[str, str] = {}
    active_cfg: Path | None = None
    if cfg_file.is_file():
        toml_paths = _read_toml_paths(cfg_file)
        active_cfg = cfg_file

    game_raw = _get_env("AVZ_AGENT_GAME_DIR", "AGENT_PVZ_GAME_DIR") or toml_paths.get("game_dir")
    llvm_raw = _get_env("AVZ_AGENT_LLVM_MINGW_DIR", "AGENT_PVZ_LLVM_MINGW_DIR") or toml_paths.get("llvm_mingw_dir")
    userdata_raw = _get_env("AVZ_AGENT_USERDATA_DIR", "AGENT_PVZ_USERDATA_DIR") or toml_paths.get("userdata_dir")
    build_raw = _get_env("AVZ_AGENT_BUILD_DIR", "AGENT_PVZ_BUILD_DIR") or toml_paths.get("build_dir")
    compiler_raw = (
        str(compiler_override)
        if compiler_override is not None
        else (_get_env("AVZ_AGENT_COMPILER", "AGENT_PVZ_COMPILER") or toml_paths.get("compiler"))
    )

    game_dir = Path(game_raw) if game_raw else None
    llvm_mingw_dir = Path(llvm_raw) if llvm_raw else None
    userdata_dir = Path(userdata_raw) if userdata_raw else _default_userdata_dir()
    build_dir = Path(build_raw) if build_raw else _default_build_dir()

    if compiler_raw:
        compiler: Path | None = Path(compiler_raw)
    else:
        compiler = _pick_tool(
            llvm_mingw_dir,
            ("i686-w64-mingw32-clang++.exe", "i686-w64-mingw32-clang++"),
        )

    archiver = _pick_tool(
        llvm_mingw_dir,
        ("i686-w64-mingw32-ar.exe", "llvm-ar.exe", "i686-w64-mingw32-ar", "llvm-ar"),
    )

    return RuntimeConfig(
        repo_root=repo_root,
        config_file=active_cfg,
        game_dir=game_dir,
        llvm_mingw_dir=llvm_mingw_dir,
        compiler=compiler,
        archiver=archiver,
        userdata_dir=userdata_dir,
        build_dir=build_dir,
        avz_dir=repo_root / DEFAULT_AVZ_REL,
        harness_dir=repo_root / DEFAULT_HARNESS_REL,
        injector_dir=repo_root / DEFAULT_INJECTOR_REL,
        saves_dir=repo_root / DEFAULT_SAVES_REL,
    )


def _run_probe(cmd: list[str], *, timeout: int = 20) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except OSError as exc:
        return -1, "", str(exc)
    except subprocess.TimeoutExpired:
        return -1, "", f"timed out after {timeout}s"


def _pick_writable_ascii_dir(preferred: Path | None = None) -> Path:
    """Return the first writable ASCII-only directory for temporary compiler probes."""
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)
    candidates.append(_default_build_dir())
    temp_dir = os.environ.get("TEMP") or os.environ.get("TMP")
    if temp_dir:
        candidates.append(Path(temp_dir) / "agent_pvz_probe")
    candidates.append(Path(tempfile.gettempdir()) / "agent_pvz_probe")
    for cand in candidates:
        if not _is_ascii_path(cand):
            continue
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_check"
            probe.write_bytes(b"")
            probe.unlink(missing_ok=True)
            return cand
        except OSError:
            continue
    raise PermissionError("No writable ASCII directory found for compiler probe.")


def probe_compiler_32bit(
    compiler: Path | None,
    *,
    build_dir: Path | None = None,
    require_experimental_library: bool = True,
) -> DoctorCheck:
    """Validate that the configured C++ compiler actually compiles 32-bit x86 C++20 code."""
    if compiler is None:
        return DoctorCheck(
            name="compiler_32bit",
            ok=False,
            detail=(
                "No 32-bit compiler found. Set llvm_mingw_dir in config/local.toml "
                "or AVZ_AGENT_LLVM_MINGW_DIR / AGENT_PVZ_LLVM_MINGW_DIR (must provide i686-w64-mingw32-clang++.exe)."
            ),
        )
    if not compiler.is_file():
        return DoctorCheck(
            name="compiler_32bit",
            ok=False,
            detail=f"Compiler executable does not exist: {compiler}",
        )

    rc_mach, out_mach, err_mach = _run_probe([str(compiler), "-dumpmachine"])
    target = out_mach.splitlines()[0].strip() if out_mach else "unknown"
    if rc_mach != 0:
        detail = err_mach or out_mach or f"exit code {rc_mach}"
        return DoctorCheck(
            name="compiler_32bit",
            ok=False,
            detail=f"Failed to invoke compiler {compiler}: {detail}",
        )

    # Probe actual 32-bit compilation (rejects 64-bit-only GCC like --disable-multilib mingw64).
    probe_root = _pick_writable_ascii_dir(build_dir)
    with tempfile.TemporaryDirectory(dir=probe_root, prefix="probe32_") as tmp:
        src = Path(tmp) / "probe32.cpp"
        obj = Path(tmp) / "probe32.o"
        src.write_text(
            "static_assert(sizeof(void*) == 4, \"PvZ requires 32-bit x86\");\n"
            "int agent_pvz_probe() { return 0; }\n",
            encoding="ascii",
        )
        flags = ["-m32", "-std=c++20"]
        if require_experimental_library:
            flags.append("-fexperimental-library")
        cmd = [str(compiler), *flags, "-c", str(src), "-o", str(obj)]
        rc, out, err = _run_probe(cmd)
        if rc != 0 or not obj.is_file():
            reason = (err or out or f"exit code {rc}").splitlines()
            snippet = " | ".join(line.strip() for line in reason[:3] if line.strip())
            if target.startswith(("x86_64", "amd64", "aarch64", "arm64")):
                return DoctorCheck(
                    name="compiler_32bit",
                    ok=False,
                    detail=(
                        f"Rejected 64-bit-only compiler {compiler} (target={target}). "
                        f"32-bit -m32 C++20 probe failed: {snippet}"
                    ),
                )
            return DoctorCheck(
                name="compiler_32bit",
                ok=False,
                detail=f"32-bit C++20 compile probe failed for {compiler} (target={target}): {snippet}",
            )

    if target.startswith(("x86_64", "amd64", "aarch64", "arm64")):
        return DoctorCheck(
            name="compiler_32bit",
            ok=False,
            detail=(
                f"Rejected non-i686 default target {target} at {compiler}; "
                "use i686-w64-mingw32-clang++.exe from llvm-mingw."
            ),
        )

    return DoctorCheck(
        name="compiler_32bit",
        ok=True,
        detail=f"{compiler} (target={target}, 32-bit C++20 probe passed)",
    )


def run_doctor(
    config: RuntimeConfig,
    *,
    check_saves: bool = True,
    check_sources: bool = True,
) -> DoctorReport:
    """Run all runtime environment checks without launching the game."""
    checks: list[DoctorCheck] = []

    py_ok = sys.version_info >= (3, 11)
    checks.append(
        DoctorCheck(
            name="python_version",
            ok=py_ok,
            detail=f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} (requires >= 3.11)",
        )
    )

    if config.config_file and config.config_file.is_file():
        checks.append(DoctorCheck(name="config_file", ok=True, detail=str(config.config_file), required=False))
    else:
        checks.append(
            DoctorCheck(
                name="config_file",
                ok=False,
                detail=f"Missing {config.repo_root / DEFAULT_LOCAL_CONFIG_REL} (copy from {EXAMPLE_CONFIG_REL})",
                required=False,
            )
        )

    checks.append(probe_compiler_32bit(config.compiler, build_dir=config.build_dir))

    if config.archiver and config.archiver.is_file():
        checks.append(DoctorCheck(name="archiver", ok=True, detail=str(config.archiver)))
    else:
        checks.append(
            DoctorCheck(
                name="archiver",
                ok=False,
                detail="Missing 32-bit archiver (i686-w64-mingw32-ar.exe or llvm-ar.exe).",
            )
        )

    launcher = config.game_launcher
    if config.game_dir is None:
        checks.append(
            DoctorCheck(
                name="game_launcher",
                ok=False,
                detail="game_dir not configured. Set paths.game_dir in config/local.toml or AVZ_AGENT_GAME_DIR / AGENT_PVZ_GAME_DIR.",
            )
        )
    elif launcher is None or not launcher.is_file():
        checks.append(
            DoctorCheck(
                name="game_launcher",
                ok=False,
                detail=f"PvZ launcher not found in {config.game_dir}",
            )
        )
    elif " " in str(config.game_dir):
        checks.append(
            DoctorCheck(
                name="game_launcher",
                ok=False,
                detail=f"game_dir must not contain spaces (PopCap launcher constraint): {config.game_dir}",
            )
        )
    else:
        checks.append(DoctorCheck(name="game_launcher", ok=True, detail=str(launcher)))

    if config.userdata_dir and config.userdata_dir.is_dir():
        checks.append(DoctorCheck(name="userdata_dir", ok=True, detail=str(config.userdata_dir)))
    else:
        checks.append(
            DoctorCheck(
                name="userdata_dir",
                ok=False,
                detail=(
                    f"userdata directory not found: {config.userdata_dir} "
                    "(check %PROGRAMDATA% or AVZ_AGENT_USERDATA_DIR / AGENT_PVZ_USERDATA_DIR)"
                ),
            )
        )

    build_ascii = _is_ascii_path(config.build_dir)
    if build_ascii:
        checks.append(DoctorCheck(name="build_dir", ok=True, detail=f"{config.build_dir} (ASCII-safe)"))
    else:
        checks.append(
            DoctorCheck(
                name="build_dir",
                ok=False,
                detail=f"build_dir must be ASCII-only for MinGW/Clang compatibility: {config.build_dir}",
            )
        )

    if check_sources:
        avz_ok = (config.avz_dir / "inc" / "avz.h").is_file() and (config.avz_dir / "src").is_dir()
        checks.append(
            DoctorCheck(
                name="avz_source",
                ok=avz_ok,
                detail=str(config.avz_dir) if avz_ok else f"Missing AvZ2 sources at {config.avz_dir} (run agents-vs-zombies deps sync)",
            )
        )
        harness_ok = config.harness_dir.is_dir() and any(config.harness_dir.glob("*.cpp"))
        checks.append(
            DoctorCheck(
                name="cpp_harness",
                ok=harness_ok,
                detail=str(config.harness_dir) if harness_ok else f"Missing harness .cpp sources at {config.harness_dir}",
            )
        )
        injector_ok = config.injector_dir.is_dir() and any(config.injector_dir.glob("*.cpp"))
        checks.append(
            DoctorCheck(
                name="cpp_injector",
                ok=injector_ok,
                detail=str(config.injector_dir) if injector_ok else f"Missing injector .cpp sources at {config.injector_dir}",
            )
        )

    if check_saves:
        missing = [name for name in EXPECTED_SAVE_FILES if not (config.saves_dir / name).is_file()]
        if not missing:
            checks.append(
                DoctorCheck(
                    name="saves",
                    ok=True,
                    detail=f"{len(EXPECTED_SAVE_FILES)}/6 empty high-flag saves present in {config.saves_dir}",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="saves",
                    ok=False,
                    detail=f"Missing save file(s) in {config.saves_dir}: {', '.join(missing)}",
                )
            )

    return DoctorReport(checks=tuple(checks))


def format_doctor_report(report: DoctorReport) -> str:
    """Format doctor report as plain ASCII-tag text with zero Emoji."""
    lines = ["[DOCTOR] Runtime environment check"]
    for item in report.checks:
        if item.ok:
            tag = "OK"
        elif item.required:
            tag = "FAIL"
        else:
            tag = "WARN"
        lines.append(f"  [{tag}] {item.name}: {item.detail}")
    lines.append("[PASS] Ready for 32-bit build and runtime." if report.ok else "[FAIL] One or more required checks failed.")
    return "\n".join(lines)
