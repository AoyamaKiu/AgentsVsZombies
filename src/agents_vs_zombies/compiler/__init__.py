"""Offline plan verification and native AvZ2 script generation."""

from .checker import check_plan
from .chunks import AnalyticalChunk, build_analytical_chunks, format_chunks_zh
from .codegen import generate_avz2_script
from .ir import PlanOp, WavePlan, WaveSpec
from .pvzt import dump_pvzt, parse_pvzt
from .report import PlanReport, format_report, format_summary_zh

__all__ = [
    "AnalyticalChunk",
    "build_analytical_chunks",
    "format_chunks_zh",
    "PlanOp",
    "WavePlan",
    "WaveSpec",
    "PlanReport",
    "check_plan",
    "generate_avz2_script",
    "dump_pvzt",
    "parse_pvzt",
    "format_report",
    "format_summary_zh",
]
