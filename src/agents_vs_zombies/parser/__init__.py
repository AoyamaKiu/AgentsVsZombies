"""Parser layer: raw wiki corpus verification/extraction and lineup codecs."""

from agents_vs_zombies.parser.corpus import (
    CorpusVerificationReport,
    corpus_stats,
    find_repo_root,
    load_manifest,
    verify_corpus,
)

from agents_vs_zombies.parser.lineup import (
    Cell,
    Lineup,
    encode_lineup_code,
    encode_lineup_string,
    parse_lineup,
    render_lineup_grid,
)

__all__ = [
    "Cell",
    "Lineup",
    "encode_lineup_code",
    "encode_lineup_string",
    "parse_lineup",
    "render_lineup_grid",
    "CorpusVerificationReport",
    "corpus_stats",
    "find_repo_root",
    "load_manifest",
    "verify_corpus",
]
