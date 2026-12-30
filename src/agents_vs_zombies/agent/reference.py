"""Reference queries and compact text views over the package tables."""
import json
import re

from agents_vs_zombies.data import (
    entity_fields, get_entity, get_topic, is_operator, load_avz_reference, load_topics,
    mechanic, resolve_entities,
)
from agents_vs_zombies.paths import find_repo_root

_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(?:```|~~~)")


def topic_index(topics):
    return "\n".join(
        f"{topic['slug']}  {topic['title']}\n  {topic['summary']}\n"
        f"  avz-agent ref --topic {topic['slug']}\n" +
        "\n".join("  " + command for command in topic["recommended_commands"])
        for topic in topics
    )


def _fields(names):
    fields = [name.casefold() for name in names]
    valid = entity_fields()
    for field in fields:
        if field not in valid:
            raise ValueError(f"未知字段 {field!r}，可用字段 {' '.join(sorted(valid))}")
    return fields


def _select(row, fields):
    if fields:
        # Keep identifiers even in heterogeneous topics. Missing values are explicit.
        return {"slug": row["slug"], **{key: row.get(key) for key in fields}}
    if "value" in row:
        keys = ("value", "unit", "formula")
    elif "armor" in row:
        keys = ("hp", "armor", "speed", "avz")
    else:
        keys = ("sun", "cd", "hp", "dmg", "interval", "lead", "avz", "pvzt", "orbit")
    return {"slug": row["slug"], "name": row["name"],
            **{key: row[key] for key in keys if row.get(key) is not None}}


def _format(row):
    def show(value):
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    return "  ".join([row["slug"]] + [f"{k}={show(v)}" for k, v in row.items() if k != "slug"])


def _doc_files():
    root = find_repo_root()
    docs_dir = root / "docs"
    if not docs_dir.is_dir():
        raise ValueError("未找到仓库 docs/ 目录")

    def _group_order(path):
        rel = path.relative_to(docs_dir).as_posix()
        if rel.startswith("knowledge/lineups/"):
            return (1, rel)
        if rel.startswith("knowledge/"):
            return (0, rel)
        if "/" not in rel:
            return (2, rel)
        if rel.startswith("algorithms/"):
            return (3, rel)
        return (4, rel)

    files = sorted(
        (p for p in docs_dir.rglob("*.md") if p.name.casefold() != "readme.md"),
        key=_group_order,
    )
    return root, files


def _scan_markdown_sections(root, path):
    lines = path.read_text(encoding="utf-8").splitlines()
    raw = []
    in_fence = False
    for idx, line in enumerate(lines, start=1):
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING_RE.match(line)
        if match:
            raw.append((idx, len(match.group(1)), match.group(2).strip()))

    rel = path.relative_to(root).as_posix()
    sections = []
    for pos, (start, level, heading) in enumerate(raw):
        end = len(lines)
        for next_start, next_level, _ in raw[pos + 1:]:
            if next_level <= level:
                end = next_start - 1
                break
        while end > start and not lines[end - 1].strip():
            end -= 1
        sections.append({
            "path": rel,
            "level": level,
            "heading": heading,
            "start": start,
            "end": end,
            "range": f"L{start}-L{end}",
            "_body": "\n".join(lines[start - 1:end]),
        })
    return sections


def doc_sections(keyword):
    root, files = _doc_files()
    all_sections = []
    for path in files:
        all_sections.extend(_scan_markdown_sections(root, path))

    query = keyword.strip().casefold()
    if not query:
        matched = [sec for sec in all_sections if sec["level"] == 2]
    else:
        matched = [
            sec for sec in all_sections
            if query in sec["heading"].casefold() or query in sec["path"].casefold()
        ]
        if not matched:
            matched = [sec for sec in all_sections if query in sec["_body"].casefold()]
            # Prefer finer level-3 sections when a level-2 parent also matches the same body text.
            l3_spans = [(s["path"], s["start"], s["end"]) for s in matched if s["level"] == 3]
            if l3_spans:
                matched = [
                    s for s in matched
                    if s["level"] == 3 or not any(
                        p == s["path"] and s["start"] <= st <= s["end"]
                        for p, st, _ in l3_spans
                    )
                ]
    if not matched:
        raise ValueError(f"未找到匹配 {keyword!r} 的文档章节，可运行 avz-agent ref --doc 查看全部目录")
    return [{k: v for k, v in sec.items() if k != "_body"} for sec in matched]


def _format_doc_sections(rows):
    return "\n".join(
        f"{row['path']}  {row['range']}  {'#' * row['level']} {row['heading']}"
        for row in rows
    )


def ref(args):
    if args.doc is not None:
        if args.items or args.fields:
            raise ValueError("--doc 不能与实体列表或 -f 同时使用")
        rows = doc_sections(args.doc)
        return rows if args.json else _format_doc_sections(rows)
    if args.topics:
        if args.items or args.fields:
            raise ValueError("--topics 仅列索引，批量查表请用 --topic")
        topics = load_topics()
        return topics if args.json else topic_index(topics)
    shared = _fields(args.fields)
    if args.topic is not None:
        if args.items:
            raise ValueError("--topic 与实体列表不能同时使用")
        slugs = get_topic(args.topic)["entries"]
        results = [_select(get_entity(slug), shared) for slug in slugs]
    else:
        if not args.items:
            raise ValueError("请指定实体、--topic 主题、--topics 或 --doc")
        results = []
        for item in args.items:
            # C:puff and X:pot are themselves operators. A further colon binds fields.
            name, fields = item, shared
            if ":" in item and not is_operator(item):
                name, suffix = item.rsplit(":", 1)
                fields = _fields(suffix.split("+"))
            rows = resolve_entities(name)
            results.extend(_select(row, fields) for row in rows)
    return results if args.json else "\n".join(map(_format, results))


def template(args):
    templates = load_avz_reference()["templates"]
    if args.name is None:
        index = [{k: row[k] for k in ("slug", "title", "summary")} for row in templates]
        return index if args.json else template_index(index)
    for row in templates:
        if row["slug"] == args.name.casefold():
            return row if args.json else row["code"]
    raise ValueError(f"未知模板 {args.name!r}，请用 avz-agent avz template 查看列表")


def template_index(rows):
    return "\n".join(f"{r['slug']}  {r['title']}  {r['summary']}" for r in rows)


def api(args):
    apis = load_avz_reference()["apis"]
    key = args.keyword.strip().casefold()
    matches = [row for row in apis if key and any(
        key in text.casefold() for text in
        (row["symbol"], row["signature"], row["purpose"], *row["pitfalls"]))]
    if not matches:
        symbols = " ".join(row["symbol"] for row in apis)
        raise ValueError(f"未找到 API {args.keyword!r}，可用符号 {symbols}")
    matches.sort(key=lambda row: row["symbol"].casefold() != key)
    if args.json:
        return matches
    return "\n\n".join(
        f"{row['symbol']}  {row['header']}\n{row['signature']}\n{row['purpose']}\n" +
        "\n".join("  - " + tip for tip in row["pitfalls"])
        for row in matches
    )


def avz_help(args):
    avz = load_avz_reference()
    return f"""AvZ2 C++20 速查
  avz-agent avz help
  avz-agent avz template [name] [--json]
  avz-agent avz api <keyword> [--json]

#include <avz.h>
void AScript() {{
    ASelectCards({{ACHERRY_BOMB, APUFF_SHROOM}});
    aCobManager.AutoSetList();
    AConnect(ATime(1, 0), [] {{
        aCobManager.Fire(2, 8.2f);
        ACard(ACHERRY_BOMB, 5, 9);
    }});
}}

{avz['meta']['coordinate_rule']}
{avz['meta']['resume_spec']}
w9/w19 在 HugeWaveCountdown() > 0 时停止补炮。
屋顶使用 RoofFire，统一提前 {mechanic('roof_fire_avz')} cs 预约。
ARemovePlant 精确铲单类时显式传 std::vector<int>{{类型}}。
无人值守原语可引入 #include <avz_auto/all.hpp>（构建与预检已自动挂载 -I cpp/ext），详见 avz-agent avz api avz_auto。

可用模板
{template_index(avz['templates'])}"""
