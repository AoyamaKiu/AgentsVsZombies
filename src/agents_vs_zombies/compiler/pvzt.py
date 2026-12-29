"""Compact effect-time tracks. Format reference (design only):
https://github.com/BlueRoseMike/pvztools/blob/main/docs/track-format.md
"""
from itertools import groupby
import re

from .ir import LAST_WAVE, WavePlan, _integer, _numbers

_PUNCT = str.maketrans("：，～＠＆；＃", ":,~@&;#")
_ALIASES = {"len": "wavelength", "speed": "game_speed"}
_ASH = {"A": "cherry", "N": "doom", "J": "jalapeno", "A'": "jalapeno"}
_COBS = {"P", "PP", "S", "SS", "B", "BB", "D", "DD"}


class _Fields(dict):
    """Keep source locations outside the validated schema."""

    def __init__(self, line, **fields):
        super().__init__(fields)
        self.lines = {None: line}


def _length(value):
    cs = round(float(value[:-1]) * 100) if value.endswith("s") else int(value)
    return _integer(cs, "wavelength", 1)


def _items(value):
    if not value or re.search(r"^,|,\s*,|,$", value):
        raise ValueError("Expected a nonempty list")
    return re.split(r"[,\s]+", value)


def _zombies(value):
    return [] if value in ("none", "[]") else _items(value)


def _header(data, line, number):
    name, sep, value = line.partition(":")
    name = name.strip().lower()
    key = _ALIASES.get(name, name)
    value = value.strip()
    if not sep:
        raise ValueError("Expected a header or wave selector")
    if key in {"rhythm", "dialect", "cards", "protect"}:
        return
    if key in data.lines:
        raise ValueError(f"Duplicate header {name}")
    data.lines[key] = number
    if key == "timing":
        if value != "effect":
            raise ValueError("Only timing: effect is supported")
        return
    if key == "slots":
        slots = {}
        for pair in _items(value):
            card, _, count = pair.partition("=")
            if card in slots:
                raise ValueError(f"Duplicate slot {card}")
            slots[card] = int(count)
        data[key] = slots
    elif key == "repeat":
        if value not in ("true", "false"):
            raise ValueError("Expected repeat: true or false")
        data[key] = value == "true"
    elif key in ("scene", "lineup"):
        data[key] = value
    elif key in ("wavelength", "len_min", "len_max"):
        data[key] = _length(value)
    elif key in ("sun", "temp_ice"):
        data[key] = int(value)
    elif key == "game_speed":
        data[key] = int(value) if value.isdecimal() else float(value)
    elif key == "zombies":
        data[key] = _zombies(value)
    else:
        raise ValueError(f"Unknown header {name!r}")


def _selector(text):
    numbers = []
    for part in text.replace("~", "-").split(","):
        span, marker, stride = part.partition("%")
        if marker and "-" not in span:
            span += f"-{LAST_WAVE}"
        if marker and (not stride.isdecimal() or int(stride) == 0):
            raise ValueError("Expected a positive wave stride")
        numbers.extend(_numbers(span)[::int(stride) if marker else 1])
    return ",".join(map(str, numbers))


def _options(parts, number):
    result = _Fields(number, ops=[])
    while len(parts) >= 2 and parts[0] in ("len", "len_min", "len_max"):
        key = _ALIASES.get(parts[0], parts[0])
        if key in result:
            raise ValueError(f"Duplicate {key}")
        result[key] = _length(parts[1])
        parts = parts[2:]
    if parts:
        if parts[0] != "zombies":
            raise ValueError("Expected optional len, len_min, len_max and zombies")
        result["zombies"] = _zombies(" ".join(parts[1:]))
    return result


def _symbol(token, number):
    item = _Fields(number)
    if token in _COBS:
        item["op"] = "cob"
    elif match := re.fullmatch(r"EE?(?:\[([^\]]+)\])?", token):
        item["op"] = "ending_cleanup"
        if match[1]:
            item["targets"] = _items(match[1].strip())
    elif token in ("CORAL", "CORAL*", "CORAL:cob"):
        # Stored coral ice is also representable in the JSON IR.
        item.update(op="coral_clear", card="cob" if token == "CORAL:cob" else "ice")
        if token.endswith("*"):
            item["stored"] = True
    elif token in ("I", "I*"):
        item.update(op="ice", stored=token.endswith("*"))
    elif token in _ASH:
        item["op"] = _ASH[token]
    elif match := re.fullmatch(r"(?:[Cc](?::(\w+))?|W)(!)?", token):
        card = "squash" if token.startswith("W") else match[1] or "puff"
        item.update(op="fodder", card=card, passive=not match[2])
    elif match := re.fullmatch(r"(?:X|SHOVEL)(?::(\w+))?", token):
        item.update(op="shovel", card=match[1] or "puff")
    else:
        raise ValueError(f"Unknown operation {token!r}")
    return item


def _operation(text, number, previous, simultaneous, ops):
    match = re.fullmatch(r"([^\s\[]+(?:\[[^\]]+\])?)(?:\s+(.*))?", text)
    if not match:
        raise ValueError("Expected an operation")
    token, args = match.groups()
    item = _symbol(token, number)
    fields = (args or "").replace("@", " @ ").split()
    end = None
    if simultaneous and (not fields or fields[0] == "@" or len(fields) == 2):
        start = previous
    elif not fields or not re.fullmatch(r"\+\d+|-?\d+(?:~-?\d+)?", fields[0]):
        raise ValueError("Expected an effect time")
    else:
        time, window, stop = fields.pop(0).partition("~")
        start = int(time)
        if time.startswith("+"):
            if previous is None:
                raise ValueError("Relative time requires a previous operation")
            start += previous
        if window:
            end = int(stop)
            if item["op"] != "fodder" or end < start:
                raise ValueError("Expected a forward fodder window")
    item["t"] = start
    if fields:
        if fields[0] == "@":
            fields.pop(0)
        if len(fields) != 2 or not fields[0].isdecimal():
            raise ValueError("Expected rows and column")
        rows, col = fields
        item["rows"] = list(map(int, rows))
        item["col"] = int(col) if col.isdecimal() else float(col)
    if token.split("[")[0] in {"PP", "SS", "BB", "DD", "EE"} and len(item.get("rows", [])) < 2:
        raise ValueError(f"{token} requires at least two rows")
    ops.append(item)
    if end is not None:
        shovel = _Fields(number, **item)
        del shovel["passive"]
        shovel.update(op="shovel", t=end)
        ops.append(shovel)
    return start


def parse_pvzt(raw: str, lineup: str | None = None) -> WavePlan:
    """Translate track syntax into the same validated schema as JSON."""
    data = _Fields(1, waves=[])
    group = step = previous = None
    number = 1
    try:
        for number, raw_line in enumerate(raw.translate(_PUNCT).splitlines(), 1):
            line = raw_line.partition("#")[0].strip()
            if not line:
                continue
            if re.match(r"[wW]\d", line):
                parts = re.sub(r"\s*,\s*", ",", line[1:]).split()
                cycle = parts[1:2] == ["cycle"]
                group = _options(parts[2:] if cycle else parts[1:], number)
                group["waves"] = _selector(parts[0])
                data["waves"].append(group)
                data.lines["waves"] = number
                if cycle:
                    del group["ops"]
                    group["cycle"] = []
                    step = None
                else:
                    step = group
                previous = None
            elif group is None:
                _header(data, line, number)
            elif line == "---" or re.match(r"step\b", line):
                if "cycle" not in group:
                    raise ValueError("Step outside cycle")
                if line == "---" and (step is None or not step["ops"]):
                    raise ValueError("Empty cycle step")
                step = _options(line.split()[1:], number)
                group["cycle"].append(step)
                previous = None
            else:
                if step is None:
                    step = _Fields(group.lines[None], ops=[])
                    group["cycle"].append(step)
                for sequence in line.split(";"):
                    for i, text in enumerate(sequence.split("&")):
                        previous = _operation(text.strip(), number, previous, i > 0, step["ops"])
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"line {number}: {exc}") from exc
    for group in data["waves"]:
        if "cycle" in group and not any(step["ops"] for step in group["cycle"]):
            raise ValueError(f"line {group.lines[None]}: Empty cycle")
    data.lines.setdefault("waves", number)
    data.lines.setdefault("lineup", 1)
    return WavePlan.from_dict(data, lineup)


def _compact_selector(numbers):
    """Shortest partition into single waves and arithmetic progressions."""
    waves = list(map(int, numbers.split(",")))
    best = [""] * (len(waves) + 1)
    for i in reversed(range(len(waves))):
        start = waves[i]
        options = [f"{start}," + best[i + 1]]
        for j in range(i + 1, len(waves)):
            stride = waves[i + 1] - start
            if waves[j] - waves[j - 1] != stride:
                break
            span = f"{start}~{waves[j]}"
            if stride > 1:
                if j == i + 1:
                    continue
                if waves[j] + stride > LAST_WAVE:
                    span = str(start)
                span += f"%{stride}"
            options.append(span + "," + best[j + 1])
        best[i] = min(options, key=lambda option: (len(option), option.count(",")))
    return best[0].rstrip(",")


def _format_op(item, show_time):
    kind = item["op"]
    rows = "".join(map(str, item.get("rows", [])))
    if kind == "cob":
        token = "PP" if len(rows) in (2, 4) else "P"
    elif kind == "ending_cleanup":
        token = "EE" if len(rows) >= 2 else "E"
        if "targets" in item:
            token += "[" + ",".join(item["targets"]) + "]"
    elif kind in ("ice", "coral_clear"):
        token = "I" if kind == "ice" else "CORAL"
        if item.get("stored"):
            token += "*"
        if item.get("card") == "cob":
            token += ":cob"
    elif kind in ("fodder", "shovel"):
        token = "C" if kind == "fodder" else "X"
        if kind == "fodder" and item["card"] == "squash":
            token = "W"
        elif item["card"] != "puff":
            token += ":" + item["card"]
        if not item.get("passive", True):
            token += "!"
    else:
        token = {"cherry": "A", "doom": "N", "jalapeno": "J"}[kind]
    if show_time:
        token += f" {item['t']}"
    if rows:
        token += f" @ {rows} {item['col']}"
    return token


def dump_pvzt(plan: WavePlan) -> str:
    """Emit the canonical text of a validated effect-time plan."""
    data = plan.to_dict()
    lines = [f"scene: {data['scene']}", f"lineup: {data['lineup']}", f"len: {data['wavelength']}"]
    if "game_speed" in data:
        lines.append(f"speed: {data['game_speed']}")
    if "sun" in data:
        lines.append(f"sun: {data['sun']}")
    if "zombies" in data:
        lines.append("zombies: " + (",".join(data["zombies"]) or "none"))
    if "temp_ice" in data:
        lines.append(f"temp_ice: {data['temp_ice']}")
    if "slots" in data:
        lines.append("slots: " + " ".join(f"{k}={v}" for k, v in data["slots"].items()))
    if "repeat" in data:
        lines.append(f"repeat: {str(data['repeat']).lower()}")

    for group in data["waves"]:
        header = "w" + _compact_selector(group["waves"])
        if "wavelength" in group:
            header += f" len {group['wavelength']}"
        for field in ("len_min", "len_max"):
            if field in group:
                header += f" {field} {group[field]}"
        if "zombies" in group:
            header += " zombies " + (",".join(group["zombies"]) or "none")
        lines.extend(["", header])
        for _, run in groupby(group["ops"], key=lambda op: op["t"]):
            lines.append(" & ".join(_format_op(item, i == 0) for i, item in enumerate(run)))
    return "\n".join(lines) + "\n"
