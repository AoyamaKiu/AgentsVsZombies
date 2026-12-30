"""Small, self-contained command guides. Examples follow examples/pe10.pvzt."""
from agents_vs_zombies.compiler.physics import THROW_X
from agents_vs_zombies.data import get_entity, load_topics, mechanic, zombie_hp
from .reference import topic_index


_WORKFLOW = (
    ("brief", "查看无尽机制和查表入口", "brief"),
    ("lineup", "解码或规范化阵型码", "lineup decode CODE"),
    ("analyze", "分析阵型覆盖和单体输出", "analyze CODE"),
    ("check-plan", "离线检查波长、复用和血量块", "check-plan examples/pe10.pvzt"),
    ("plan", "在 JSON 和 .pvzt 间转换计划", "plan convert examples/pe10.pvzt"),
    ("gen-script", "从计划生成 AvZ2 C++20", "gen-script examples/pe10.pvzt --output plan.cpp"),
    ("check-script", "静态检查脚本及可选编译探测", "check-script plan.cpp --no-compile"),
    ("run", "运行工作区实验或预览运行配置", "run --workspace workspaces/demo --dry-run"),
    ("diagnose", "离线分析遥测记录", "diagnose telemetry.jsonl --chunks"),
    ("ref", "查实体、机制或专题", "ref 红眼 玉米炮 -f hp avz"),
    ("calc", "计算位移、命中、残血或炮飞时刻", "calc hp-chunk giga 550 --aim 8.2"),
    ("avz", "查 AvZ2 模板和 API 签名", "avz api RoofFire"),
)


def _overview():
    lines = ["avz-agent <命令> [参数]", "各命令可加 -h 查看参数。CODE 代表阵型码。", "", "工作流命令"]
    for name, summary, example in _WORKFLOW:
        lines.extend([f"{name}  {summary}", f"  avz-agent {example}", ""])
    lines.extend("""专题导航
  avz-agent help pvzt       轨道语法与完整范例
  avz-agent help rhythm     节奏命名、波长与冷却
  avz-agent avz help        C++20 骨架与脚本守卫
  avz-agent ref --topics    主题索引和推荐命令
  avz-agent ref --doc [词]  理论文档章节与精确行号索引

按需检索
  avz-agent ref --topic ash_and_cob -f sun cd interval lead
  avz-agent ref --doc 轨道
  avz-agent ref giga:hp+speed sunflower -f sun
  avz-agent calc hp-chunk 红眼 550 900 --snow --ice 200 600
  avz-agent calc cob --scene RE --tail 5 --aim 6.25 --hit 550
  avz-agent avz template avz-auto-cleanup
  avz-agent avz api avz_auto --json""".splitlines())
    return "\n".join(lines)


_PVZT = """.pvzt 按生效时刻填写，单位 cs，行列从 1 起。
scene 场景，lineup 阵型码，len 默认波长，可用 len_min / len_max 约束。
slots 声明各卡槽数，temp_ice 声明白昼临时存冰数。
w1~7%3 选择第 1、4、7 波，逗号并列波段。波头可覆盖 len。
w1~8 cycle 依次轮转各步，用独占一行的 --- 分步。
PP 双炮，EE 收尾双炮，@ 25 表示第 2、5 路。
I 直接种冰，I* 唤醒存冰，CORAL 清珊瑚，CORAL:cob 用炮清珊瑚。
A 樱桃，N 毁灭菇，J 辣椒，C:puff 放垫材，X 铲除。
& 同时生效，+N 相对上次生效延后 N cs。

范例
scene: PE
lineup: LI43NMQIf+0BJn+XFVJsVKYzdt9sSCAUtBC4dszuTGQYUlTsWEF5Vg==
len: 750
slots: cherry=1 ice=1
temp_ice: 0
w1~8,11~18
PP 550 @ 25 8.2
w9,19 len 3000
PP 550 @ 25 8.2
EE +750 @ 25 8.2; EE +750 @ 25 8.2; EE +750 @ 25 8.2
w10 len 800
PP 600 @ 25 8.8 & A @ 5 9
w20 len 3050
CORAL 100 @ 3 8
PP 600 @ 25 8.25; EE 1300 @ 25 8.2; EE 2050 @ 25 8.2; EE 2800 @ 25 8.2"""


def _rhythm():
    # docs/knowledge/03-orbit-and-rhythm-theory.md, D series and P5.
    return f"""节奏与名义波长（cs）
P5-750       5 个加速波，每波 750，周期 3750（examples/pe10.pvzt）
D4 / ch4     1800 + 1800
D5 / ch5     1500 + 1500 + 600
对 D6 / ch6  1200 + 600 + 1200 + 600
邻 D6 / 邻ch6  1200 + 1200 + 600 + 600
谱面 600 是节奏简记。实际最短波长 {mechanic('wave_min')} cs，刷新判定 {mechanic('refresh')} cs。
同炮复用至少 {mechanic('cob_cd')} cs，轮间过场 {mechanic('round_transition')} cs。
冰卡冷却 {get_entity('ice_shroom')['cd']} cs，检查存冰余量与卡槽。
详见 avz-agent ref --topic rhythm_and_refresh"""


def help_topic(args):
    topic = args.topic.casefold()
    if not topic:
        return _overview()
    if topic == "pvzt":
        return _PVZT
    if topic == "rhythm":
        return _rhythm()
    raise ValueError(f"未知帮助专题 {topic!r}，可用 pvzt、rhythm 或 avz-agent avz help")


def brief(args):
    flight = mechanic("cob_flight")
    land, empty = map(int, flight["land"].split("~"))
    garg, giga = zombie_hp("garg"), zombie_hp("giga")
    rules = [
        f"最短波长 {mechanic('wave_min')} cs，刷新判定 {mechanic('refresh')} cs。",
        f"轮间过场 {mechanic('round_transition')} cs，同炮复用冷却 {mechanic('cob_cd')} cs。",
        f"陆路/泳池水路炮飞行 {land}/{flight['pool']} cs，陆路空行最多延迟 +{empty-land} cs。",
        f"屋顶实际飞行 {flight['roof']} cs，AvZ2 RoofFire {mechanic('roof_fire_avz')} cs 统一预约。",
        f"樱桃等灰烬生效 {get_entity('cherry_bomb')['lead']} cs，单次 {mechanic('ash_damage')} HP。",
        f"白眼/红眼巨人 {garg}/{giga} HP，半血投鬼须存活、仍持小鬼且 x > {THROW_X} px。",
        f"投鬼血量严格小于一半，白眼 < {garg//2}，红眼 < {giga//2}。",
        f"寒冰菇冷却 {get_entity('ice_shroom')['cd']} cs，冻结和减速共享 {mechanic('ice_chill_total')} cs。",
        f"旗帜波普通出生点右移 {mechanic('flag_offset')} px，特殊出生点查 spawn。",
        "w9/w19 收尾先检查 ANowWave()，HugeWaveCountdown() > 0 时停止补炮。",
        "--resume-save 续档初始化须置于 AScript() 顶层，在 ASelectCards 后建立炮表与存冰。",
    ]
    routes = [
        "查实体与常量  avz-agent ref 红眼 3475",
        "按实体选字段  avz-agent ref giga:hp+speed sunflower -f sun",
        "查一组专题    avz-agent ref --topic giants_and_imp",
        "查理论行号    avz-agent ref --doc 轨道",
        "算血量块      avz-agent calc hp-chunk giga 550 --aim 8.2 --ash 1",
        "算发炮时刻    avz-agent calc cob --scene PE --row 3 --hit 550",
        "查脚本模板    avz-agent avz template avz-auto-cleanup",
        "查接口与原语  avz-agent avz api avz_auto",
        "查命令与专题  avz-agent help",
    ]
    topics = load_topics()
    if args.json:
        return dict(rules=rules, routes=routes, topics=topics)
    return "\n".join(["无尽核心机制", *rules, "", "工具检索", *routes, "",
                      "分主题查表索引", topic_index(topics)])
