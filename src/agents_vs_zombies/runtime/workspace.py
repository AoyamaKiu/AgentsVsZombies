"""Local strategy workspaces and immutable per-run archives."""

from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import shutil
import tomllib

from agents_vs_zombies.analyzer import analyze_lineup, format_analysis_report
from agents_vs_zombies.diagnostics import convert_bmp_to_png
from agents_vs_zombies.parser.lineup import Lineup, parse_lineup


@dataclass(frozen=True)
class Workspace:
    path: Path
    script_path: Path
    lineup_code: str
    lineup: Lineup
    rounds: int
    speed: float


def _validate(rounds, speed):
    if type(rounds) is not int or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    if type(speed) not in (int, float) or not math.isfinite(speed) or speed <= 0:
        raise ValueError("speed must be finite and positive")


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
    script = path / "script.cpp"
    if not script.is_file():
        raise FileNotFoundError(script)
    rounds, speed = data.get("rounds", 3), data.get("speed", 3.0)
    _validate(rounds, speed)
    return Workspace(path, script, code, lineup, rounds, speed)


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


def archive_run(workspace_dir: Path, run_config_path: Path, telemetry_path: Path,
                battle_report_text: str, incidents_dir: Path | None = None,
                hp_chunks_text: str | None = None) -> Path:
    run = _new_run(Path(workspace_dir) / "runs")
    shutil.copy2(run_config_path, run / "run_config.json")
    shutil.copy2(telemetry_path, run / "telemetry.jsonl")
    replacements = {}
    if incidents_dir is not None:
        battle_report_text = convert_incidents(Path(incidents_dir), run / "incidents",
                                               battle_report_text, replacements=replacements)
    (run / "battle_report.md").write_text(battle_report_text, encoding="utf-8")
    if hp_chunks_text is not None:
        for original, relative in replacements.items():
            hp_chunks_text = hp_chunks_text.replace(original, relative)
        (run / "hp_chunks.md").write_text(hp_chunks_text, encoding="utf-8")
    return run
