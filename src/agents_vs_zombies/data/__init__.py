"""Cached, read-only by convention, package reference tables."""
from functools import lru_cache
from importlib import resources
import json
import re


@lru_cache(maxsize=None)
def _load(table):
    path = resources.files(__package__).joinpath(table + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


def load_plants():
    return _load("plants")["entries"]


def load_zombies():
    return _load("zombies")["entries"]


def load_mechanics():
    return _load("mechanics")["entries"]


def load_topics():
    return _load("topics")["entries"]


def load_avz_reference():
    return _load("avz_reference")


@lru_cache
def _entities():
    rows = load_plants() + load_zombies() + load_mechanics()
    index = {row["slug"]: row for row in rows}
    if len(index) != len(rows):
        raise ValueError("Duplicate reference slug")
    return index


def get_entity(slug):
    return _entities()[slug.casefold()]


def mechanic(slug):
    return get_entity(slug)["value"]


def get_topic(slug):
    for topic in load_topics():
        if slug.casefold() in (topic["slug"], topic["title"].casefold()):
            return topic
    raise ValueError(f"未知主题 {slug!r}，请用 avz-agent ref --topics 查看索引")


def entity_fields():
    return set().union(*_entities().values())


@lru_cache
def _lookup():
    names, symbols, tags, numbers = {}, {}, {}, {}

    def add(index, key, row):
        index.setdefault(key.strip().casefold(), {})[row["slug"]] = row

    for row in _entities().values():
        for key in (row["slug"], *row["name"].values(), *row["aliases"]):
            add(names, key, row)
        if row.get("avz"):
            add(names, row["avz"], row)
        for field in ("pvzt", "orbit"):
            if row.get(field):
                add(symbols, row[field], row)
                for token in row[field].split("/"):
                    add(symbols, token, row)
        for tag in row["tags"]:
            add(tags, tag, row)
        for field in ("hp", "sun", "cd", "dmg", "interval", "lead"):
            if row.get(field) is not None:
                add(numbers, str(row[field]), row)
        for number in _constants(row.get("value")):
            add(names, str(number), row)
    # Compound and cleanup shots use the same cannon (compiler/pvzt.py).
    for symbol in ("pp", "dd", "ss", "bb", "e", "ee", "coral:cob"):
        symbols.setdefault(symbol, symbols["p"])
    return names, symbols, tags, numbers


def _constants(value):
    if isinstance(value, (int, float)):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _constants(item)
    elif isinstance(value, str) and re.fullmatch(r"\d+~\d+", value):
        yield from value.split("~")


def is_operator(query):
    return query.casefold() in _lookup()[1]


def resolve_entities(query):
    """Prefer exact identifiers, then symbols, tags and finally name fragments."""
    key = str(query).strip().casefold()
    names, symbols, tags, numbers = _lookup()
    tag = {"垫材": "fodder", "巨人": "giant", "灰烬": "ash"}.get(key, key)
    matches = names.get(key) or symbols.get(key) or tags.get(tag) or numbers.get(key)
    if not matches and len(key) >= 2 and not key.isdecimal():
        matches = {slug: row for name, group in names.items() if key in name
                   for slug, row in group.items()}
    if not matches:
        raise ValueError(f"未知实体 {query!r}，可查 sunflower、cob_cannon、giga、refresh 或 ref --topics")
    return list(matches.values())


def zombie_hp(slug):
    """Body plus first-class armor for the modeled walking enemies."""
    zombie = get_entity(slug)
    return zombie["hp"] + (zombie["armor"]["helm"] or 0)


def initial_speed_range(slug):
    """First speed pair in the reference, in increasing order."""
    text = get_entity(slug)["speed"]
    match = re.search(r"(\d+\.\d+)(?:~| -> )(\d+\.\d+)", text)
    if not match:
        raise ValueError(f"Invalid speed range for {slug}: {text}")
    return tuple(sorted(map(float, match.groups())))


def walking_speed(slug):
    """Decode only the first gait (before a vault or a change of state)."""
    text = get_entity(slug)["speed"]
    match = re.search(r"(\d+) 段", text)
    if not match:
        raise ValueError(f"Invalid walking speed for {slug}: {text}")
    return (*initial_speed_range(slug), int(match[1]))


def blast(slug):
    entry = get_entity(slug)
    match = re.fullmatch(r"px \(行范围 (\d+)\)", entry["unit"])
    if not match:
        raise ValueError(f"Invalid blast unit for {slug}")
    return entry["value"], int(match[1])
