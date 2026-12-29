"""Safe template and checkpoint staging, one-time cold backup, and restore.

Save slot numbering matches PvZ GameMode enum values via GetSavedGameName():
- external/PlantsVsZombies-decompilation/ConstEnums.h:L354-L371
- external/PlantsVsZombies-decompilation/Lawn/LawnCommon.cpp:L119-L123
  DE -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_1 (11) -> game1_11.dat
  NE -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_2 (12) -> game1_12.dat
  PE -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_3 (13) -> game1_13.dat
  FE -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_4 (14) -> game1_14.dat
  RE -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_5 (15) -> game1_15.dat
  ME -> GAMEMODE_SURVIVAL_ENDLESS_STAGE_5 (15) -> game1_15.dat (modified Roof Endless save)
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import tempfile


BACKUP_SUFFIX = ".bak.orig"


@dataclass(frozen=True)
class SceneSaveSpec:
    """Mapping between an endless scene code, PvZ GameMode, save slot, and template file."""

    scene: str
    game_mode: int
    slot: int
    filename: str


SCENE_SAVE_SPECS: dict[str, SceneSaveSpec] = {
    "DE": SceneSaveSpec(scene="DE", game_mode=11, slot=11, filename="DE_2022f_empty.dat"),
    "NE": SceneSaveSpec(scene="NE", game_mode=12, slot=12, filename="NE_2022f_empty.dat"),
    "PE": SceneSaveSpec(scene="PE", game_mode=13, slot=13, filename="PE_2022f_empty.dat"),
    "FE": SceneSaveSpec(scene="FE", game_mode=14, slot=14, filename="FE_2022f_empty.dat"),
    "RE": SceneSaveSpec(scene="RE", game_mode=15, slot=15, filename="RE_2022f_empty.dat"),
    "ME": SceneSaveSpec(scene="ME", game_mode=15, slot=15, filename="ME_2022f_empty.dat"),
}


@dataclass(frozen=True)
class StageResult:
    """Outcome of staging a save file into userdata."""

    scene: str
    slot: int
    game_mode: int
    source_path: Path
    target_path: Path
    backup_path: Path | None
    backup_created: bool
    bytes_written: int


def get_scene_save_spec(scene: str) -> SceneSaveSpec:
    """Look up save specification for a 2-letter scene code."""
    key = scene.strip().upper()
    if key not in SCENE_SAVE_SPECS:
        known = ", ".join(SCENE_SAVE_SPECS)
        raise ValueError(f"Unknown scene {scene!r}; expected one of: {known}")
    return SCENE_SAVE_SPECS[key]


def save_filename_for_slot(slot: int, profile_id: int = 1) -> str:
    if slot < 0 or profile_id < 1:
        raise ValueError(f"Invalid save slot ({slot}) or profile_id ({profile_id})")
    return f"game{profile_id}_{slot}.dat"


def backup_path_for(target_path: Path) -> Path:
    return target_path.with_name(target_path.name + BACKUP_SUFFIX)


def _atomic_copy_with_size_check(src: Path, dst: Path) -> int:
    """Copy src to dst atomically within dst.parent and assert byte-count conservation."""
    src_size = src.stat().st_size
    if src_size <= 0:
        raise ValueError(f"Source save file is empty: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(src, tmp_path)
        copied_size = tmp_path.stat().st_size
        if copied_size != src_size:
            raise RuntimeError(
                f"Save copy size mismatch for {src.name}: expected {src_size} bytes, got {copied_size}"
            )
        os.replace(tmp_path, dst)
        return copied_size
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def stage_empty_save(
    scene: str,
    saves_dir: Path,
    userdata_dir: Path,
    *,
    slot: int | None = None,
    profile_id: int = 1,
) -> StageResult:
    """Safely overwrite game<profile>_<slot>.dat with the scene's empty high-flag save.

    Creates a one-time cold backup (<target>.bak.orig) before the first overwrite.
    Existing cold backups are never replaced.
    """
    spec = get_scene_save_spec(scene)
    src_path = saves_dir / spec.filename
    if not src_path.is_file():
        raise FileNotFoundError(f"Empty save template not found: {src_path}")
    return stage_save_file(src_path, scene, userdata_dir, slot=slot, profile_id=profile_id)


def validate_save_file(source_path: str | Path) -> Path:
    path = Path(source_path)
    if path.suffix.lower() != ".dat":
        raise ValueError(f"Expected a .dat save file: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"Save file not found: {path}")
    if path.stat().st_size <= 0:
        raise ValueError(f"Source save file is empty: {path}")
    return path


def stage_save_file(
    source_path: Path,
    scene: str,
    userdata_dir: Path,
    *,
    slot: int | None = None,
    profile_id: int = 1,
) -> StageResult:
    """Stage a validated save atomically, preserving the original slot once."""
    spec = get_scene_save_spec(scene)
    target_slot = spec.slot if slot is None else slot
    src_path = validate_save_file(source_path)

    userdata_dir.mkdir(parents=True, exist_ok=True)
    target_path = userdata_dir / save_filename_for_slot(target_slot, profile_id=profile_id)
    bak_path = backup_path_for(target_path)
    backup_created = False

    if target_path.exists() and not bak_path.exists():
        _atomic_copy_with_size_check(target_path, bak_path)
        backup_created = True

    bytes_written = _atomic_copy_with_size_check(src_path, target_path)
    return StageResult(
        scene=spec.scene,
        slot=target_slot,
        game_mode=spec.game_mode,
        source_path=src_path,
        target_path=target_path,
        backup_path=bak_path if bak_path.exists() else None,
        backup_created=backup_created,
        bytes_written=bytes_written,
    )


def restore_save(
    scene_or_slot: str | int,
    userdata_dir: Path,
    *,
    profile_id: int = 1,
) -> tuple[Path, Path, int]:
    """Restore a save slot from its one-time cold backup (*.bak.orig)."""
    if isinstance(scene_or_slot, int):
        target_slot = scene_or_slot
    else:
        raw = scene_or_slot.strip()
        if raw.isdigit():
            target_slot = int(raw)
        else:
            target_slot = get_scene_save_spec(raw).slot

    target_path = userdata_dir / save_filename_for_slot(target_slot, profile_id=profile_id)
    bak_path = backup_path_for(target_path)
    if not bak_path.is_file():
        raise FileNotFoundError(f"Cold backup not found: {bak_path}")

    restored_bytes = _atomic_copy_with_size_check(bak_path, target_path)
    return bak_path, target_path, restored_bytes
