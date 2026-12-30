"""Reference queries and compact text views over the package tables."""
import json

from agents_vs_zombies.data import (
    entity_fields, get_entity, get_topic, is_operator, load_avz_reference, load_topics,
    mechanic, resolve_entities,
)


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


def ref(args):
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
            raise ValueError("请指定实体、--topic 主题或 --topics")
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

可用模板
{template_index(avz['templates'])}"""
