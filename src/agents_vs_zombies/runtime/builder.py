"""Subprocess-driven 32-bit llvm-mingw builder for AvZ2, harness, injector, and scripts."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Iterable, Sequence

from agents_vs_zombies.runtime.config import RuntimeConfig


COMMON_CXX_FLAGS: tuple[str, ...] = ("-m32", "-std=c++20", "-O2", "-Wall")
AVZ_EXTRA_FLAGS: tuple[str, ...] = ("-fexperimental-library",)
HARNESS_EXTRA_FLAGS: tuple[str, ...] = ("-fexperimental-library",)
SCRIPT_EXTRA_FLAGS: tuple[str, ...] = ("-fexperimental-library",)
DLL_LINK_FLAGS: tuple[str, ...] = (
    "-shared",
    "-m32",
    "-fexperimental-library",
    "-static-libgcc",
    "-static-libstdc++",
)
INJECTOR_LINK_FLAGS: tuple[str, ...] = ("-m32", "-municode", "-static")
INJECTOR_WIN_LIBS: tuple[str, ...] = ("-lkernel32", "-luser32")
DEFAULT_WIN_LIBS: tuple[str, ...] = ("-lgdi32", "-luser32", "-lkernel32", "-ldbghelp")


class BuildError(RuntimeError):
    """Raised when a 32-bit compile, archive, or link step fails."""


@dataclass(frozen=True)
class BuildArtifacts:
    """Paths produced by the 32-bit runtime builder."""

    build_dir: Path
    avz_lib: Path
    harness_lib: Path
    injector_exe: Path
    script_obj: Path
    session_dll: Path
    rebuilt: tuple[str, ...]


def _require_ascii_dir(path: Path, label: str) -> Path:
    if not str(path).isascii():
        raise BuildError(f"{label} must be an ASCII-only path for MinGW/Clang: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _toolchain_env(config: RuntimeConfig) -> dict[str, str]:
    env = os.environ.copy()
    if config.llvm_mingw_dir is not None:
        bin_dir = str(config.llvm_mingw_dir / "bin")
        existing = env.get("PATH", "")
        env["PATH"] = f"{bin_dir}{os.pathsep}{existing}" if existing else bin_dir
    return env


def _run_tool(cmd: Sequence[str], *, env: dict[str, str], label: str) -> None:
    proc = subprocess.run(
        list(cmd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        details = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        raise BuildError(f"{label} failed (exit {proc.returncode}):\n{details}")


def _fingerprint_inputs(
    sources: Sequence[Path],
    include_dirs: Sequence[Path],
    flags: Sequence[str],
    compiler: Path,
    *,
    hash_contents: bool = False,
) -> str:
    """Compute a deterministic cache key from source/header mtimes, sizes, and compiler flags."""
    digest = hashlib.sha256()
    digest.update(str(compiler).encode("utf-8"))
    for flag in flags:
        digest.update(b"\0")
        digest.update(flag.encode("utf-8"))
    for src in sorted(sources):
        st = src.stat()
        digest.update(b"\nS:")
        digest.update(f"{src}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
        if hash_contents:
            digest.update(hashlib.sha256(src.read_bytes()).digest())
    for inc in sorted(include_dirs):
        if not inc.is_dir():
            continue
        for hdr in sorted(inc.rglob("*")):
            if hdr.is_file() and hdr.suffix.lower() in (".h", ".hpp", ".inl"):
                st = hdr.stat()
                digest.update(b"\nH:")
                digest.update(f"{hdr}:{st.st_size}:{st.st_mtime_ns}".encode("utf-8"))
                if hash_contents:
                    digest.update(hashlib.sha256(hdr.read_bytes()).digest())
    return digest.hexdigest()


def _cache_matches(stamp_file: Path, output_file: Path, key: str) -> bool:
    if not output_file.is_file() or not stamp_file.is_file():
        return False
    try:
        data = json.loads(stamp_file.read_text(encoding="utf-8"))
        return data.get("key") == key
    except Exception:
        return False


def _write_stamp(stamp_file: Path, key: str, extra: dict | None = None) -> None:
    payload = {"key": key}
    if extra:
        payload.update(extra)
    stamp_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _object_name(src: Path, root: Path) -> str:
    rel = src.relative_to(root).as_posix()
    short_hash = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:8]
    return f"{src.stem}_{short_hash}.o"


def _compile_static_lib(
    *,
    label: str,
    compiler: Path,
    archiver: Path,
    env: dict[str, str],
    sources: Sequence[Path],
    source_root: Path,
    include_dirs: Sequence[Path],
    flags: Sequence[str],
    obj_dir: Path,
    out_lib: Path,
    stamp_file: Path,
    force: bool = False,
) -> bool:
    if not sources:
        raise BuildError(f"No .cpp sources found for {label} under {source_root}")
    key = _fingerprint_inputs(sources, include_dirs, flags, compiler)
    if not force and _cache_matches(stamp_file, out_lib, key):
        return False

    obj_dir.mkdir(parents=True, exist_ok=True)
    out_lib.parent.mkdir(parents=True, exist_ok=True)
    inc_flags: list[str] = []
    for inc in include_dirs:
        inc_flags.extend(["-I", str(inc)])

    objects: list[Path] = []
    for src in sorted(sources):
        obj = obj_dir / _object_name(src, source_root)
        objects.append(obj)
        cmd = [str(compiler), *flags, *inc_flags, "-c", str(src), "-o", str(obj)]
        _run_tool(cmd, env=env, label=f"compile {label}:{src.name}")

    if out_lib.exists():
        out_lib.unlink()
    _run_tool([str(archiver), "rcs", str(out_lib), *(str(o) for o in objects)], env=env, label=f"archive {label}")
    _write_stamp(stamp_file, key, {"sources": len(sources), "lib": str(out_lib)})
    return True


def _collect_cpp_files(directories: Iterable[Path]) -> list[Path]:
    files: list[Path] = []
    for directory in directories:
        if directory.is_dir():
            files.extend(sorted(p for p in directory.glob("*.cpp") if p.is_file()))
    return files


def _require_toolchain(config: RuntimeConfig) -> tuple[Path, Path]:
    if config.compiler is None or not config.compiler.is_file():
        raise BuildError("32-bit compiler not configured or missing (run `agents-vs-zombies doctor`).")
    if config.archiver is None or not config.archiver.is_file():
        raise BuildError("32-bit archiver not configured or missing (run `agents-vs-zombies doctor`).")
    return config.compiler, config.archiver


def build_base_artifacts(
    config: RuntimeConfig,
    *,
    force: bool = False,
) -> tuple[Path, Path, Path, list[str]]:
    """Build and cache libavz.a, libagent_harness.a, and injector.exe in an ASCII build dir."""
    compiler, archiver = _require_toolchain(config)
    build_dir = _require_ascii_dir(config.build_dir, "build_dir")
    env = _toolchain_env(config)
    rebuilt: list[str] = []

    avz_src_dir = config.avz_dir / "src"
    avz_minhook_dir = avz_src_dir / "minhook"
    avz_inc_dir = config.avz_dir / "inc"
    avz_sources = _collect_cpp_files((avz_src_dir, avz_minhook_dir))
    avz_lib = build_dir / "lib" / "libavz.a"
    if _compile_static_lib(
        label="libavz",
        compiler=compiler,
        archiver=archiver,
        env=env,
        sources=avz_sources,
        source_root=avz_src_dir,
        include_dirs=(avz_inc_dir, avz_minhook_dir),
        flags=(*COMMON_CXX_FLAGS, *AVZ_EXTRA_FLAGS),
        obj_dir=build_dir / "obj" / "avz",
        out_lib=avz_lib,
        stamp_file=build_dir / "stamps" / "libavz.json",
        force=force,
    ):
        rebuilt.append("libavz.a")

    harness_sources = _collect_cpp_files((config.harness_dir,))
    harness_lib = build_dir / "lib" / "libagent_harness.a"
    if _compile_static_lib(
        label="libagent_harness",
        compiler=compiler,
        archiver=archiver,
        env=env,
        sources=harness_sources,
        source_root=config.harness_dir,
        include_dirs=(config.harness_dir, avz_inc_dir),
        flags=(*COMMON_CXX_FLAGS, *HARNESS_EXTRA_FLAGS),
        obj_dir=build_dir / "obj" / "harness",
        out_lib=harness_lib,
        stamp_file=build_dir / "stamps" / "libagent_harness.json",
        force=force,
    ):
        rebuilt.append("libagent_harness.a")

    injector_sources = _collect_cpp_files((config.injector_dir,))
    if not injector_sources:
        raise BuildError(f"No injector .cpp sources found under {config.injector_dir}")
    injector_exe = build_dir / "bin" / "injector.exe"
    injector_stamp = build_dir / "stamps" / "injector.json"
    injector_flags = (*COMMON_CXX_FLAGS, *INJECTOR_LINK_FLAGS, *INJECTOR_WIN_LIBS)
    inj_key = _fingerprint_inputs(injector_sources, (config.injector_dir,), injector_flags, compiler)
    if force or not _cache_matches(injector_stamp, injector_exe, inj_key):
        injector_exe.parent.mkdir(parents=True, exist_ok=True)
        injector_stamp.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(compiler),
            *COMMON_CXX_FLAGS,
            *INJECTOR_LINK_FLAGS,
            *(str(s) for s in injector_sources),
            *INJECTOR_WIN_LIBS,
            "-o",
            str(injector_exe),
        ]
        _run_tool(cmd, env=env, label="build injector.exe")
        _write_stamp(injector_stamp, inj_key, {"exe": str(injector_exe)})
        rebuilt.append("injector.exe")

    return avz_lib, harness_lib, injector_exe, rebuilt


def build_session(
    config: RuntimeConfig,
    script_path: Path,
    *,
    force_base: bool = False,
    output_dll: Path | None = None,
) -> BuildArtifacts:
    """Compile a pure AvZ2 script and link it with libagent_harness.a and libavz.a."""
    if not script_path.is_file():
        raise BuildError(f"Strategy script not found: {script_path}")

    compiler, _ = _require_toolchain(config)
    build_dir = _require_ascii_dir(config.build_dir, "build_dir")
    env = _toolchain_env(config)

    # Ensure stamp directory exists before base builds write into it.
    (build_dir / "stamps").mkdir(parents=True, exist_ok=True)
    avz_lib, harness_lib, injector_exe, rebuilt = build_base_artifacts(config, force=force_base)

    session_dir = build_dir / "session"
    session_dir.mkdir(parents=True, exist_ok=True)

    # Copy script to an ASCII filename inside session_dir so non-ASCII script paths never trip clang.
    staged_script = session_dir / "user_script.cpp"
    avz_inc_dir = config.avz_dir / "inc"
    ext_dir = config.repo_root / "cpp" / "ext"
    flags = (*COMMON_CXX_FLAGS, *SCRIPT_EXTRA_FLAGS)
    script_key = _fingerprint_inputs(
        [script_path], (avz_inc_dir, ext_dir), flags, compiler, hash_contents=True
    )
    script_stamp = session_dir / "script.o.json"

    script_obj = session_dir / "script.o"
    session_dll = output_dll if output_dll is not None else (session_dir / "run_session.dll")
    session_dll.parent.mkdir(parents=True, exist_ok=True)

    compile_cmd = [
        str(compiler),
        *flags,
        "-I",
        str(avz_inc_dir),
        "-I",
        str(ext_dir),
        "-c",
        str(staged_script),
        "-o",
        str(script_obj),
    ]
    if force_base or not _cache_matches(script_stamp, script_obj, script_key):
        script_stamp.unlink(missing_ok=True)
        staged_script.write_bytes(script_path.read_bytes())
        _run_tool(compile_cmd, env=env, label=f"compile {script_path.name}")
        _write_stamp(script_stamp, script_key)
        rebuilt.append(script_obj.name)

    # Whole-archive keeps self-registering AOrdered*Hook objects in libagent_harness.a
    # and DllMain / __AScriptHook in libavz.a alive during static linking.
    link_cmd = [
        str(compiler),
        *DLL_LINK_FLAGS,
        str(script_obj),
        "-Wl,--whole-archive",
        str(harness_lib),
        str(avz_lib),
        "-Wl,--no-whole-archive",
        *DEFAULT_WIN_LIBS,
        "-o",
        str(session_dll),
    ]
    # Keep a separate link stamp so a failed link or a changed output path retries.
    link_stamp = session_dir / "link.json"
    link_key = _fingerprint_inputs(
        [script_obj, harness_lib, avz_lib], (), [*link_cmd, script_key], compiler
    )
    if rebuilt or not _cache_matches(link_stamp, session_dll, link_key):
        link_stamp.unlink(missing_ok=True)
        _run_tool(link_cmd, env=env, label=f"link {session_dll.name}")
        _write_stamp(link_stamp, link_key)
        rebuilt.append(session_dll.name)

    return BuildArtifacts(
        build_dir=build_dir,
        avz_lib=avz_lib,
        harness_lib=harness_lib,
        injector_exe=injector_exe,
        script_obj=script_obj,
        session_dll=session_dll,
        rebuilt=tuple(rebuilt),
    )
