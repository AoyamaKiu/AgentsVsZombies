"""Argument definitions and output handling for the offline query commands."""
import argparse
import json
import sys

from . import calc, guide, reference


def _run(args):
    try:
        result = args.query(args)
        text = result if isinstance(result, str) else json.dumps(
            result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (ValueError, OverflowError) as exc:
        print(f"avz-agent {args.command}: {exc}", file=sys.stderr)
        return 2
    print(text, end="" if text.endswith("\n") else "\n")
    return 0


def _command(group, name, summary, query, *, json_output=True):
    parser = group.add_parser(name, help=summary, description=summary, allow_abbrev=False)
    parser.set_defaults(handler=_run, query=query)
    if json_output:
        parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    return parser


def _column(text):
    value = float(text)
    if not 1 <= value <= 9:
        raise argparse.ArgumentTypeError("落点列须在 1..9")
    return value


def register(group):
    _command(group, "brief", "无尽机制与主题索引", guide.brief)
    help_parser = _command(group, "help", "命令示例或专题速查", guide.help_topic, json_output=False)
    help_parser.add_argument("topic", nargs="?", default="", help="pvzt 或 rhythm")

    ref = _command(group, "ref", "批量查表，例如 ref giga:hp+speed sunflower -f sun", reference.ref)
    ref.add_argument("items", nargs="*", metavar="item", help="实体名或 实体:字段1+字段2")
    ref.add_argument("-f", "--fields", nargs="+", default=[], help="共享字段，放在实体之后")
    topics = ref.add_mutually_exclusive_group()
    topics.add_argument("--topic", help="按主题批量查表")
    topics.add_argument("--topics", action="store_true", help="列出全部主题")
    topics.add_argument("--doc", nargs="?", const="", default=None, metavar="keyword",
                        help="按关键词查公开文档章节与精确行号区间，留空列全部主章节")

    actions = group.add_parser("avz", help="AvZ2 C++20 速查").add_subparsers(required=True)
    _command(actions, "help", "语法与高频陷阱", reference.avz_help, json_output=False)
    template = _command(actions, "template", "模板列表或代码", reference.template)
    template.add_argument("name", nargs="?")
    api = _command(actions, "api", "按符号、用途或陷阱检索", reference.api)
    api.add_argument("keyword")

    actions = group.add_parser("calc", help="血量块与炮飞计算").add_subparsers(required=True)
    hp = _command(actions, "hp-chunk", "计算位置包络、同行炮命中和残血", calc.hp_chunk)
    cob = _command(actions, "cob", "换算实际发炮与生效时刻", calc.cob)
    scenes = ("DE", "NE", "PE", "FE", "RE", "ME")
    hp.add_argument("zombie")
    hp.add_argument("times", type=float, nargs="+", metavar="t", help="波内时刻 cs")
    hp.add_argument("--snow", action="store_true", help="考虑冰瓜溅射")
    hp.add_argument("--ice", nargs="+", action="extend", type=float, default=[], metavar="cs",
                    help="冰点列在查询时刻之后，如 giga 550 --snow --ice 200 600。"
                         "前置时用 -- 分隔，如 --ice 200 600 -- giga 550")
    hp.add_argument("--flag", action="store_true", help="旗帜波出生点")
    hp.add_argument("--scene", type=str.upper, choices=scenes, default="PE")
    hp.add_argument("--aim", type=_column, help="同行炮落点列，负余量表示越界")
    hp.add_argument("--ash", type=int, help="已命中的灰烬数")
    hp.add_argument("--dmg", type=int, help="额外伤害 HP，与灰烬累加")

    cob.add_argument("--scene", type=str.upper, choices=scenes, required=True)
    cob.add_argument("--row", type=int, default=1, help="目标行，默认 1")
    cob.add_argument("--tail", type=int, choices=range(1, 9), help="屋顶炮尾列")
    cob.add_argument("--aim", type=_column, default=9, help="目标列，默认 9")
    direction = cob.add_mutually_exclusive_group(required=True)
    direction.add_argument("--fire", type=int, help="发炮时刻 cs")
    direction.add_argument("--hit", type=int, help="生效时刻 cs")
