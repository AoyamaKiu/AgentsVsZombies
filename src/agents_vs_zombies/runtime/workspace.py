"""Local strategy workspaces and immutable per-run archives."""

from dataclasses import dataclass, field
from datetime import datetime
import json
import math
from pathlib import Path
import re
import shutil
import tomllib

from agents_vs_zombies.analyzer import analyze_lineup, format_analysis_report
from agents_vs_zombies.diagnostics import convert_bmp_to_png
from agents_vs_zombies.parser.lineup import Lineup, parse_lineup
from agents_vs_zombies.runtime.saves import _atomic_copy_with_size_check


CHECKPOINT_MODES = ("on_loss", "always", "off")
RUN_CONFIG_KEYS: frozenset[str] = frozenset({
    "checkpoint_mode",
    "checkpoint_window",
    "resume_save",
    "workspace",
    "script",
    "lineup",
    "rounds",
    "speed",
    "zombies",
    "zombie_mode",
    "initial_sun",
    "reset_card_cds_on_start",
    "unlimited_sun",
    "auto_collect",
    "background_running",
    "reset_lineup_each_round",
    "reset_cobs_each_round",
    "capture_avz_logger",
    "stage_save",
    "launch_if_needed",
    "timeout",
    "idle_timeout",
    "fail_on_core_loss",
    "fail_fast_add",
    "fail_fast_remove",
    "capture_incidents",
    "max_incidents",
    "sampling_rules",
})
WORKSPACE_META_KEYS: frozenset[str] = frozenset({"name", "scene"})
_BOOL_KEYS: frozenset[str] = frozenset({
    "reset_card_cds_on_start",
    "unlimited_sun",
    "auto_collect",
    "background_running",
    "reset_lineup_each_round",
    "reset_cobs_each_round",
    "capture_avz_logger",
    "stage_save",
    "launch_if_needed",
    "fail_on_core_loss",
    "capture_incidents",
})


@dataclass(frozen=True)
class Workspace:
    path: Path
    script_path: Path
    lineup_code: str
    lineup: Lineup
    rounds: int
    speed: float
    run_options: dict = field(default_factory=dict)


def _validate(rounds, speed):
    if type(rounds) is not int or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    if type(speed) not in (int, float) or not math.isfinite(speed) or speed <= 0:
        raise ValueError("speed must be finite and positive")


def validate_checkpoints(mode: str, window: int) -> None:
    if mode not in CHECKPOINT_MODES:
        raise ValueError(f"checkpoint_mode must be one of {CHECKPOINT_MODES}")
    if type(window) is not int or not 0 <= window <= 2**31 - 1:
        raise ValueError("checkpoint_window must be a non-negative integer within C++ int range")


def _resolve_relative_path(raw: str, base_dir: Path) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else (base_dir / path).resolve()


def _copy_sampling_rules(rules: dict) -> dict:
    copied = dict(rules)
    if isinstance(copied.get("diagnostics"), dict):
        copied["diagnostics"] = dict(copied["diagnostics"])
    return copied


def normalize_run_overrides(data: dict, *, base_dir: Path, allow_meta: bool = False) -> dict:
    """Validate and normalize run configuration fields relative to base_dir."""
    from agents_vs_zombies.runtime.runner import parse_cells_arg, parse_zombies_arg

    if not isinstance(data, dict):
        raise ValueError("Run configuration root must be an object/table")
    allowed = RUN_CONFIG_KEYS | WORKSPACE_META_KEYS if allow_meta else RUN_CONFIG_KEYS
    unknown = sorted(set(data.keys()) - allowed)
    if unknown:
        raise ValueError(f"Unknown run configuration key(s): {', '.join(unknown)}")

    validate_checkpoints(data.get("checkpoint_mode", "on_loss"), data.get("checkpoint_window", 5))
    base_dir = Path(base_dir).resolve()
    result: dict = {}
    for key, value in data.items():
        if key in WORKSPACE_META_KEYS:
            continue
        if key in _BOOL_KEYS:
            if type(value) is not bool:
                raise ValueError(f"{key} must be a boolean")
            result[key] = value
        elif key in ("checkpoint_mode", "checkpoint_window"):
            result[key] = value
        elif key == "resume_save":
            if value is None:
                result[key] = None
            elif isinstance(value, (str, Path)) and Path(value).suffix.lower() == ".dat":
                result[key] = _resolve_relative_path(str(value), base_dir)
            else:
                raise ValueError("resume_save must be a .dat path")
        elif key == "rounds":
            if type(value) is not int or value < 1:
                raise ValueError("rounds must be a positive integer")
            result[key] = value
        elif key == "speed":
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("speed must be finite and positive")
            result[key] = float(value)
        elif key == "initial_sun":
            if value is None:
                result[key] = None
            elif type(value) is int:
                result[key] = None if value < 0 else value
            else:
                raise ValueError("initial_sun must be an integer (negative keeps save sun) or null")
        elif key in ("timeout", "idle_timeout"):
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{key} must be finite and non-negative")
            result[key] = float(value)
        elif key == "max_incidents":
            if type(value) is not int or value < 0:
                raise ValueError("max_incidents must be a non-negative integer")
            result[key] = value
        elif key == "zombie_mode":
            if not isinstance(value, str) or value not in ("average", "internal"):
                raise ValueError("zombie_mode must be 'average' or 'internal'")
            result[key] = value
        elif key == "lineup":
            if not isinstance(value, str) or not value.strip():
                raise ValueError("lineup must be a non-empty string")
            result[key] = value
        elif key in ("workspace", "script"):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} must be a non-empty path string")
            result[key] = _resolve_relative_path(value, base_dir)
        elif key == "zombies":
            if isinstance(value, str):
                result[key] = parse_zombies_arg(value)
            elif isinstance(value, (list, tuple)):
                parsed: list[int] = []
                for item in value:
                    if type(item) is not int or not (0 <= item <= 32):
                        raise ValueError(f"Zombie ID out of range (0..32): {item!r}")
                    parsed.append(item)
                result[key] = tuple(parsed)
            else:
                raise ValueError("zombies must be an array of integers or a string")
        elif key in ("fail_fast_add", "fail_fast_remove"):
            result[key] = parse_cells_arg(value)
        elif key == "sampling_rules":
            if isinstance(value, str):
                rules_path = _resolve_relative_path(value, base_dir)
                rules = json.loads(rules_path.read_text(encoding="utf-8-sig"))
                if not isinstance(rules, dict):
                    raise ValueError("sampling_rules file must contain a JSON object")
                result[key] = _copy_sampling_rules(rules)
            elif isinstance(value, dict):
                result[key] = _copy_sampling_rules(value)
            else:
                raise ValueError("sampling_rules must be a table/object or JSON file path")
    return result


def load_run_config_file(path: Path | str) -> dict:
    """Load and validate a .toml or .json run configuration file (stdlib only)."""
    cfg_path = Path(path).resolve()
    raw = cfg_path.read_text(encoding="utf-8-sig")
    suffix = cfg_path.suffix.lower()
    if suffix == ".toml":
        data = tomllib.loads(raw)
    elif suffix == ".json":
        data = json.loads(raw)
    else:
        raise ValueError(f"Unsupported run config format: {cfg_path.suffix!r} (expected .toml or .json)")
    return normalize_run_overrides(data, base_dir=cfg_path.parent, allow_meta=False)


def merge_run_overrides(*layers: dict | None) -> dict:
    """Merge run option dicts from lowest to highest precedence."""
    merged: dict = {}
    rules: dict = {}
    for layer in layers:
        if not layer:
            continue
        layer_rules = layer.get("sampling_rules")
        if layer_rules is not None:
            if (isinstance(layer_rules.get("diagnostics"), dict)
                    and isinstance(rules.get("diagnostics"), dict)):
                diag = {**rules["diagnostics"], **layer_rules["diagnostics"]}
                rules.update(layer_rules)
                rules["diagnostics"] = diag
            else:
                rules.update(_copy_sampling_rules(layer_rules))
        for key, value in layer.items():
            if key == "sampling_rules":
                continue
            merged[key] = value
            if key in ("capture_incidents", "max_incidents"):
                rules[key] = value
    if rules:
        merged["sampling_rules"] = rules
    return merged


def init_workspace(root: Path, name: str, lineup_code: str, rounds=3, speed=3.0) -> Path:
    """Create a new workspace under a repository root without replacing edits."""
    if not name.strip() or name in (".", "..") or any(c in name for c in "/\\:"):
        raise ValueError("Expected one workspace directory name")
    _validate(rounds, speed)
    lineup = parse_lineup(lineup_code)
    note = format_analysis_report(analyze_lineup(lineup))
    directory = Path(root) / "workspaces" / name
    directory.mkdir(parents=True, exist_ok=False)
    fields = dict(name=name, lineup=lineup_code, scene=lineup.scene, rounds=rounds, speed=speed)
    config = "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items())
    config += '# checkpoint_mode = "on_loss"\n# checkpoint_window = 5\n# resume_save = "runs/.../checkpoints/r1_w14.dat"\n'
    (directory / "workspace.toml").write_text(config, encoding="utf-8")
    (directory / "script.cpp").write_text(
        "#include <avz.h>\n\nvoid AScript()\n{\n    // Add card selection and strategy here.\n}\n",
        encoding="utf-8")
    (directory / "report.md").write_text(note + "\n", encoding="utf-8")
    return directory


def load_workspace(path: Path) -> Workspace:
    path = Path(path).resolve()
    data = tomllib.loads((path / "workspace.toml").read_text(encoding="utf-8-sig"))
    code = data.get("lineup")
    lineup = parse_lineup(code)
    if data.get("scene", lineup.scene) != lineup.scene:
        raise ValueError("Workspace scene differs from lineup")
    run_options = normalize_run_overrides(data, base_dir=path, allow_meta=True)
    run_options.pop("workspace", None)
    script = run_options.get("script") or (path / "script.cpp")
    if not script.is_file():
        raise FileNotFoundError(script)
    rounds, speed = run_options.get("rounds", 3), run_options.get("speed", 3.0)
    _validate(rounds, speed)
    return Workspace(path, script, code, lineup, rounds, speed, run_options=run_options)


def _new_run(directory: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    index = 0
    while True:
        path = directory / (stamp if not index else f"{stamp}_{index}")
        try:
            path.mkdir(parents=True)
            return path
        except FileExistsError:
            index += 1


def convert_incidents(source: Path, target: Path, text: str, *,
                      replacements: dict[str, str] | None = None) -> str:
    """Keep the original BMP on conversion failure. Use portable paths in archives."""
    if not source.is_dir():
        return text
    target.mkdir(parents=True, exist_ok=True)
    for bmp in source.iterdir():
        if not bmp.is_file() or bmp.suffix.lower() != ".bmp":
            continue
        try:
            image = convert_bmp_to_png(bmp, target / (bmp.stem + ".png"))
        except (ValueError, OSError):
            image = target / bmp.name
            if bmp != image:
                shutil.copy2(bmp, image)
        relative = f"incidents/{image.name}" if source != target else image.as_posix()
        for original in (str(bmp), bmp.as_posix(), f"incidents/{bmp.name}"):
            text = text.replace(original, relative)
            if replacements is not None:
                replacements[original] = relative
    return text


def _archive_checkpoints(source: Path, run: Path, resume_args: tuple[str, ...]) -> str:
    """Archive only files still in the rolling window, including saves preceding a torn event."""
    files = [p for p in source.glob("*.dat") if p.is_file()]
    if not files:
        return ""
    names = {path.name for path in files}
    events = {}
    with (run / "telemetry.jsonl").open("rb") as stream:
        for line in stream:
            if b'"checkpoint"' not in line:
                continue
            try:
                event = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                if stream.read().strip():
                    raise ValueError("Invalid checkpoint telemetry") from None
                break
            if event.get("event") == "checkpoint" and event.get("file") in names:
                events[event["file"]] = event

    dest = run / "checkpoints"
    records = []
    for path in files:
        match = re.fullmatch(r"r(\d+)_w(\d+)\.dat", path.name)
        if not match:
            raise ValueError(f"Unexpected checkpoint filename: {path.name}")
        index, wave = map(int, match.groups())
        event = events.get(path.name, {})
        if event and (event.get("round_index"), event.get("wave")) != (index, wave):
            raise ValueError(f"Checkpoint telemetry mismatch: {path.name}")
        size = _atomic_copy_with_size_check(path, dest / path.name)
        records.append(dict(file=path.name, round_index=index, wave=wave, bytes=size,
                            game_clock=event.get("game_clock"), sun=event.get("sun"),
                            cob_count=event.get("cob_count")))
    records.sort(key=lambda row: (row["round_index"], row["wave"]))
    if {p.name for p in dest.glob("*.dat")} != names:
        raise RuntimeError("Checkpoint archive file set mismatch")
    (dest / "manifest.json").write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")

    def quote(arg: str) -> str:
        return "'" + arg.replace("'", "''") + "'"

    lines = ["", "", "## 复现快照", ""]
    lines.extend(f"- 第 {r['round_index']} 轮第 {r['wave']} 波 `checkpoints/{r['file']}`" for r in records)
    latest = (dest / records[-1]["file"]).resolve()
    args = " ".join(arg if arg.startswith("--") else quote(arg) for arg in resume_args)
    lines.extend(["", "从最近一波复现", "", "```powershell",
                  f"avz-agent run {args} --resume-save {quote(str(latest))}", "```", ""])
    return "\n".join(lines)


def archive_run(workspace_dir: Path, run_config_path: Path, telemetry_path: Path,
                battle_report_text: str, incidents_dir: Path | None = None,
                hp_chunks_text: str | None = None, checkpoints_dir: Path | None = None,
                resume_args: tuple[str, ...] | None = None) -> Path:
    run = _new_run(Path(workspace_dir) / "runs")
    shutil.copy2(run_config_path, run / "run_config.json")
    shutil.copy2(telemetry_path, run / "telemetry.jsonl")
    replacements = {}
    if incidents_dir is not None:
        battle_report_text = convert_incidents(Path(incidents_dir), run / "incidents",
                                               battle_report_text, replacements=replacements)
    if checkpoints_dir is not None:
        args = resume_args or ("--workspace", str(Path(workspace_dir).resolve()), "--stage-save")
        battle_report_text += _archive_checkpoints(checkpoints_dir, run, args)
    (run / "battle_report.md").write_text(battle_report_text, encoding="utf-8")
    if hp_chunks_text is not None:
        for original, relative in replacements.items():
            hp_chunks_text = hp_chunks_text.replace(original, relative)
        (run / "hp_chunks.md").write_text(hp_chunks_text, encoding="utf-8")
    if checkpoints_dir is not None and checkpoints_dir.is_dir():
        # Only remove files we successfully archived. Never recursively delete a caller's directory.
        for path in (run / "checkpoints").glob("*.dat"):
            (checkpoints_dir / path.name).unlink()
        if not any(checkpoints_dir.iterdir()):
            checkpoints_dir.rmdir()
    return run
