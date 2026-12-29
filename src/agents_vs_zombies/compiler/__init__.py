"""M2a offline chessboard reasoning and plan verification."""

from .checker import check_plan
from .chunks import AnalyticalChunk, build_analytical_chunks, format_chunks_zh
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
    "dump_pvzt",
    "parse_pvzt",
    "format_report",
    "format_summary_zh",
]
