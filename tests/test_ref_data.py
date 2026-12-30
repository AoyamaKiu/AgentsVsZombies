"""WP-2A reference data layer: encoding, schema, conservation and cross checks.

Validates src/agents_vs_zombies/data/*.json against the authoritative
knowledge docs and the physics/combat/ir source modules:

- all five JSON files parse, are non-empty, UTF-8 without BOM and emoji-free;
- required fields are present with legal value types;
- global slugs and case-insensitive aliases hold no conflicts;
- topics.json entries reference existing slugs only (zero dangling refs);
- key constants match compiler/physics.py, analyzer/combat.py and compiler/ir.py.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "agents_vs_zombies" / "data"

import sys
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies.compiler import ir
from agents_vs_zombies.compiler import physics
from agents_vs_zombies.analyzer import combat


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


PLANTS = load("plants.json")["entries"]
ZOMBIES = load("zombies.json")["entries"]
MECHANICS = load("mechanics.json")["entries"]
TOPICS = load("topics.json")["entries"]
AVZ = load("avz_reference.json")

SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
FODDER_CARD_RE = re.compile(r"(?:C|X):([a-z_]+)")


def by_slug(entries):
    return {e["slug"]: e for e in entries}


class EncodingTests(unittest.TestCase):
    FILES = ("plants.json", "zombies.json", "mechanics.json", "topics.json",
             "avz_reference.json")

    def test_utf8_without_bom(self):
        for name in self.FILES:
            with self.subTest(name=name):
                raw = (DATA / name).read_bytes()
                self.assertFalse(raw.startswith(b"\xef\xbb\xbf"),
                                  f"{name} must not start with a UTF-8 BOM")

    def test_no_emoji(self):
        # Repo rule: plain text, no emoji. Block the main emoji planes.
        for name in self.FILES:
            with self.subTest(name=name):
                text = (DATA / name).read_text(encoding="utf-8")
                bad = [ch for ch in text if 0x1F000 <= ord(ch)]
                self.assertEqual(bad, [], f"{name} contains emoji code points")

    def test_non_empty(self):
        for name in ("plants.json", "zombies.json", "mechanics.json",
                     "topics.json"):
            with self.subTest(name=name):
                self.assertTrue(load(name)["entries"], f"{name} is empty")
        self.assertTrue(AVZ["templates"])
        self.assertTrue(AVZ["apis"])


class SchemaTests(unittest.TestCase):
    def check_common(self, entry):
        self.assertRegex(entry["slug"], SLUG_RE)
        self.assertIsInstance(entry["name"], dict)
        self.assertTrue(entry["name"].get("zh"))
        self.assertTrue(entry["name"].get("en"))
        aliases = entry["aliases"]
        self.assertIsInstance(aliases, list)
        self.assertTrue(all(isinstance(a, str) and a for a in aliases))
        tags = entry["tags"]
        self.assertIsInstance(tags, list)
        self.assertTrue(tags)
        self.assertTrue(all(isinstance(t, str) and t for t in tags))
        source = entry["source"]
        self.assertIsInstance(source, list)
        self.assertTrue(source)
        self.assertTrue(all(isinstance(s, str) and s for s in source))

    def test_plants_schema(self):
        for p in PLANTS:
            with self.subTest(slug=p.get("slug")):
                self.check_common(p)
                for field in ("avz", "pvzt", "orbit", "range", "notes"):
                    value = p.get(field)
                    self.assertTrue(value is None or isinstance(value, str))
                for field in ("sun", "cd", "hp", "dmg", "interval", "lead"):
                    value = p.get(field)
                    self.assertTrue(value is None or isinstance(value, int),
                                    f"{p['slug']}.{field} must be int or null")
                dps = p.get("dps")
                self.assertTrue(dps is None or isinstance(dps, (int, float)))
                self.assertIsInstance(p["sleep"], bool)

    def test_zombies_schema(self):
        for z in ZOMBIES:
            with self.subTest(slug=z.get("slug")):
                self.check_common(z)
                self.assertIsInstance(z["avz"], str)
                self.assertIsInstance(z["hp"], int)
                armor = z["armor"]
                self.assertIsInstance(armor, dict)
                self.assertEqual(set(armor), {"helm", "shield", "flying", "refresh_hp"})
                for value in armor.values():
                    self.assertTrue(value is None or isinstance(value, int))
                self.assertIsInstance(z["speed"], str)
                spawn = z["spawn"]
                self.assertIsInstance(spawn, dict)
                self.assertEqual(set(spawn), {"x", "flag_shift_px", "note"})
                x = spawn["x"]
                if x is not None:
                    self.assertEqual(len(x), 2)
                    self.assertTrue(all(isinstance(v, int) for v in x))
                shift = spawn["flag_shift_px"]
                self.assertTrue(shift is None or isinstance(shift, int))
                hitbox = z["hitbox"]
                self.assertIsInstance(hitbox, dict)
                self.assertEqual(set(hitbox), {"defense", "attack"})
                for rect in hitbox.values():
                    self.assertEqual(len(rect), 4)
                    self.assertTrue(all(isinstance(v, int) for v in rect))
                immune = z["immune"]
                self.assertIsInstance(immune, list)
                self.assertTrue(all(isinstance(i, str) for i in immune))
                self.assertIsInstance(z["special"], str)
                self.assertTrue(z["special"])

    def test_mechanics_schema(self):
        for m in MECHANICS:
            with self.subTest(slug=m.get("slug")):
                self.check_common(m)
                self.assertIsNotNone(m["value"], f"{m['slug']}.value is null")
                for field in ("unit", "formula", "notes"):
                    value = m.get(field)
                    self.assertTrue(value is None or isinstance(value, str))
                self.assertIsInstance(m["unit"], str)
                self.assertIsInstance(m["formula"], str)
                self.assertTrue(m["formula"])

    def test_topics_schema(self):
        for t in TOPICS:
            with self.subTest(slug=t.get("slug")):
                self.assertRegex(t["slug"], SLUG_RE)
                for field in ("title", "summary"):
                    self.assertIsInstance(t[field], str)
                    self.assertTrue(t[field])
                self.assertIsInstance(t["entries"], list)
                self.assertTrue(t["entries"])
                cmds = t["recommended_commands"]
                self.assertIsInstance(cmds, list)
                self.assertTrue(cmds)
                self.assertTrue(all(isinstance(c, str) and c for c in cmds))


class UniquenessTests(unittest.TestCase):
    ENTITIES = PLANTS + ZOMBIES + MECHANICS

    def test_slug_unique_case_insensitive(self):
        seen = {}
        for e in self.ENTITIES:
            key = e["slug"].lower()
            self.assertNotIn(key, seen,
                             f"slug '{key}' duplicated by {e['slug']}")
            seen[key] = e["slug"]
        topic_keys = {t["slug"].lower() for t in TOPICS}
        overlap = topic_keys & set(seen)
        self.assertEqual(overlap, set(),
                         "topic slugs must not shadow entity slugs")

    def test_aliases_no_global_conflicts(self):
        owners = {}
        for e in self.ENTITIES:
            for name in (e["slug"], *e["aliases"]):
                key = name.lower()
                if key in owners and owners[key] != e["slug"]:
                    self.fail(f"alias '{name}' of {e['slug']} conflicts with "
                              f"{owners[key]}")
                owners[key] = e["slug"]

    def test_no_duplicate_entries(self):
        for group, name in ((PLANTS, "plants"), (ZOMBIES, "zombies"),
                            (MECHANICS, "mechanics"), (TOPICS, "topics")):
            slugs = [e["slug"] for e in group]
            self.assertEqual(len(slugs), len(set(slugs)), f"{name} dup slugs")


class TopicReferenceTests(unittest.TestCase):
    def test_entries_resolve(self):
        known = {e["slug"] for e in PLANTS + ZOMBIES + MECHANICS}
        for t in TOPICS:
            for ref in t["entries"]:
                self.assertIn(ref, known,
                              f"topic '{t['slug']}' dangles on '{ref}'")


class AvzReferenceTests(unittest.TestCase):
    REQUIRED_TEMPLATES = {"main-loop", "special-wave", "threat-query",
                          "fodder", "safe-fire", "avz-auto-cleanup",
                          "avz-auto-defense"}
    AVZ1_BANNED = ("SetTime(", "OpenMultipleEffective(", "pao_operator",
                   "ice_filler.", "InsertTimeOperation(", "GetRunningWave(")
    REQUIRED_APIS = {"aCobManager", "aCobManager.RoofFire", "aCobManager.Skip",
                     "aIceFiller", "aAliveZombieFilter", "ACard",
                     "ARemovePlant", "AConnect", "ACoLaunch",
                     "AGetMainObject", "ANowWave", "AIce3",
                     "avz_auto::QueryThreats", "avz_auto::DetectZombieProfile",
                     "avz_auto::SmartCleanup", "avz_auto::SafePlant",
                     "avz_auto::SmartFodder", "avz_auto::AutoRepair"}

    def test_template_set(self):
        self.assertEqual({t["slug"] for t in AVZ["templates"]},
                         self.REQUIRED_TEMPLATES)

    def test_avz_auto_symbols_match_headers(self):
        ext_root = ROOT / "cpp" / "ext"
        avz_auto_apis = [a for a in AVZ["apis"] if a["header"].startswith("avz_auto/")]
        self.assertGreaterEqual(len(avz_auto_apis), 6)
        for entry in avz_auto_apis:
            header = ext_root / entry["header"]
            self.assertTrue(header.is_file(), f"missing header {entry['header']}")
            text = header.read_text(encoding="utf-8")
            symbol = entry["symbol"].removeprefix("avz_auto::")
            self.assertRegex(text, rf"\b{re.escape(symbol)}\b",
                             f"{entry['symbol']} not found in {entry['header']}")

    def test_templates_pure_avz2(self):
        for t in AVZ["templates"]:
            for field in ("title", "summary", "code"):
                self.assertTrue(t[field])
            self.assertIn("avz.h", t["code"])
            for banned in self.AVZ1_BANNED:
                self.assertNotIn(banned, t["code"],
                                  f"{t['slug']} leaks AvZ1 API {banned}")

    def test_resume_and_huge_wave_guards(self):
        codes = {t["slug"]: t["code"] for t in AVZ["templates"]}
        strip_comments = lambda code: "\n".join(
            line.split("//", 1)[0] for line in code.splitlines())
        for slug in ("special-wave", "safe-fire"):
            code = strip_comments(codes[slug])
            self.assertIn("HugeWaveCountdown", code,
                          f"{slug} must guard via HugeWaveCountdown (315ca32)")
            self.assertNotIn("RefreshCountdown() <= 200", code)
        main = strip_comments(codes["main-loop"])
        # 315ca32: initialization lives at AScript() top level, before any
        # AConnect scheduling, never only inside ATime(1, -599).
        self.assertLess(main.index("SetList"), main.index("AConnect"))
        self.assertNotIn("ATime(1, -599)", main)

    def test_api_catalog(self):
        symbols = {a["symbol"] for a in AVZ["apis"]}
        self.assertLessEqual(self.REQUIRED_APIS, symbols)
        for a in AVZ["apis"]:
            for field in ("symbol", "signature", "header", "purpose"):
                self.assertTrue(a[field])
            self.assertIsInstance(a["pitfalls"], list)
            self.assertTrue(a["pitfalls"])
            self.assertTrue(a["source"])


class CrossCheckTests(unittest.TestCase):
    """Key constants must agree with the existing solver modules."""

    def mechanics(self, slug):
        return by_slug(MECHANICS)[slug]["value"]

    def test_physics_constants(self):
        self.assertEqual(self.mechanics("cob_cd"), physics.COB_CD)
        self.assertEqual(self.mechanics("ash_damage"), physics.ASH_DAMAGE)
        self.assertEqual(self.mechanics("blast_radius_cob"),
                         physics.DEFAULT_BLAST[0])
        self.assertEqual(self.mechanics("blast_radius_doom"),
                         physics.DOOM_BLAST[0])
        self.assertEqual(self.mechanics("round_transition"),
                         physics.ROUND_TRANSITION_CS)
        # Board-wide chill is 2000 cs; physics models the effective 1999.
        self.assertEqual(self.mechanics("ice_chill_total"),
                         physics.CHILL_CS + 1)
        self.assertEqual(self.mechanics("flag_offset"), physics.FLAG_SHIFT)
        self.assertEqual(self.mechanics("dancer_summon"), physics.SUMMON)
        self.assertEqual(self.mechanics("backup_rise"), physics.RISE_CS)
        self.assertEqual(self.mechanics("ice3"), [106, 211])

    def test_roof_flight_table(self):
        table = self.mechanics("roof_flight_table")
        self.assertEqual(table["threshold"],
                         [pair[0] for pair in physics.ROOF_FLIGHT])
        self.assertEqual(table["flight"],
                         [pair[1] for pair in physics.ROOF_FLIGHT])

    def test_cob_flight_scenes(self):
        flight = self.mechanics("cob_flight")
        self.assertEqual(flight["pool"],
                         physics.flight_cs("PE", 3, 1))
        self.assertEqual(flight["land"], "373~376")
        self.assertEqual(physics.flight_cs("DE", 1, 1), 373)

    def test_combat_enemies(self):
        self.assertEqual(self.mechanics("giant_smash"),
                         [combat.SMASH_CS, combat.CHILLED_SMASH_CS])
        zombies = by_slug(ZOMBIES)
        self.assertEqual(zombies["giga"]["hp"], combat.GIGA.hp)
        self.assertEqual(zombies["garg"]["hp"], combat.GARG_HP)
        self.assertEqual(zombies["zomboni"]["hp"], combat.ZOMBONI.hp)
        football = zombies["football"]
        self.assertEqual(football["hp"] + football["armor"]["helm"],
                         combat.FOOTBALL.hp)

    def test_hitboxes(self):
        # combat.Enemy stores (offset, width) pairs; JSON stores full
        # (ox, oy, w, h) rects, so offset matches index 0 and width index 2.
        zombies = by_slug(ZOMBIES)
        for slug, enemy in (("giga", combat.GIGA), ("zomboni", combat.ZOMBONI),
                            ("football", combat.FOOTBALL)):
            box = zombies[slug]["hitbox"]
            self.assertEqual(box["defense"][0], enemy.defense[0])
            self.assertEqual(box["defense"][2], enemy.defense[1])
            self.assertEqual(box["attack"][0], enemy.attack[0])
            self.assertEqual(box["attack"][2], enemy.attack[1])
        # Giant boxes must also match the physics module.
        self.assertEqual(zombies["giga"]["hitbox"]["defense"],
                         list(physics.GIANT))
        self.assertEqual(zombies["giga"]["hitbox"]["attack"],
                         [-30, -38, 89, 154])

    def test_spawns(self):
        zombies = by_slug(ZOMBIES)
        for slug, span in physics.SPECIAL.items():
            self.assertEqual(zombies[slug]["spawn"]["x"], list(span),
                             f"{slug} spawn mismatch")
            self.assertEqual(zombies[slug]["spawn"]["flag_shift_px"], 0)
        self.assertEqual(zombies["football"]["spawn"]["x"], [780, 819])
        self.assertEqual(zombies["football"]["spawn"]["flag_shift_px"], 40)

    def test_speed_parameters(self):
        zombies = by_slug(ZOMBIES)
        for slug in ("giga", "garg", "pole", "football"):
            vmin, vmax, _ = physics.SPEED[slug]
            text = zombies[slug]["speed"]
            self.assertIn(f"{vmin:.2f}".rstrip("0").rstrip("."), text)
            self.assertIn(f"{vmax:.2f}", text)

    def test_pvzt_fodder_cards(self):
        cards = set()
        for p in PLANTS:
            if p["pvzt"]:
                cards.update(FODDER_CARD_RE.findall(p["pvzt"]))
        self.assertEqual(cards, ir.FODDER)

    def test_ir_enemy_slugs(self):
        slugs = {z["slug"] for z in ZOMBIES}
        self.assertLessEqual(set(ir.ENEMIES), slugs)
        self.assertLessEqual({"imp", "backup"}, slugs)

    def test_refresh_contribution_row(self):
        # Weight x refresh HP / 10000, spot-checked against 02 section 4.2.
        zombies = by_slug(ZOMBIES)
        self.assertEqual(zombies["giga"]["armor"]["refresh_hp"], 6000)
        self.assertEqual(zombies["garg"]["armor"]["refresh_hp"], 3000)
        self.assertEqual(zombies["zomboni"]["armor"]["refresh_hp"], 1350)
        self.assertEqual(zombies["football"]["armor"]["refresh_hp"], 1670)
        self.assertEqual(zombies["buckethead"]["armor"]["refresh_hp"], 1370)
        self.assertEqual(zombies["screen_door"]["armor"]["refresh_hp"], 490)


class CoverageTests(unittest.TestCase):
    """Deliverable scope guards for the WP-2A batch."""

    def test_counts(self):
        self.assertGreaterEqual(len(PLANTS), 25)
        self.assertGreaterEqual(len(ZOMBIES), 20)
        self.assertGreaterEqual(len(MECHANICS), 50)
        self.assertGreaterEqual(len(TOPICS), 9)
        self.assertGreaterEqual(len(AVZ["templates"]), 7)
        self.assertGreaterEqual(len(AVZ["apis"]), 30)

    def test_workorder_named_mechanics(self):
        slugs = {m["slug"] for m in MECHANICS}
        for required in ("refresh", "wave_min", "cob_cd", "cob_flight",
                         "ice3", "roof_flight_table", "flag_offset",
                         "imp_throw", "dancer_summon",
                         "prewave_flag_countdown", "round_transition"):
            self.assertIn(required, slugs)

    def test_workorder_named_plants(self):
        slugs = {p["slug"] for p in PLANTS}
        for required in ("cob_cannon", "ice_shroom", "coffee_bean",
                         "imitator", "doom_shroom", "cherry_bomb", "jalapeno",
                         "squash", "pumpkin", "lily_pad", "flower_pot",
                         "gloom_shroom", "tall_nut", "puff_shroom",
                         "sun_shroom"):
            self.assertIn(required, slugs)

    def test_workorder_named_zombies(self):
        slugs = {z["slug"] for z in ZOMBIES}
        for required in ("giga", "garg", "imp", "zomboni", "digger",
                         "dancing", "backup", "jack_in_the_box", "catapult",
                         "ladder", "football", "balloon", "dolphin", "bungee",
                         "pole", "buckethead", "screen_door"):
            self.assertIn(required, slugs)


if __name__ == "__main__":
    unittest.main()
