"""Offline contracts for the query commands and packaged resources."""
from contextlib import redirect_stderr, redirect_stdout
from importlib import resources
from io import StringIO
import json
from pathlib import Path
import sys
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agents_vs_zombies import data
from agents_vs_zombies.analyzer import combat
from agents_vs_zombies.cli import main
from agents_vs_zombies.compiler import WavePlan, check_plan, physics


class QueryCase(unittest.TestCase):
    def plain(self, text):
        self.assertFalse(any(ord(ch) >= 0x1F000 for ch in text))
        self.assertNotIn("dev" + "_notes", text)
        self.assertNotIn(str(ROOT), text)
        self.assertNotRegex(text, r"(?i)\b[a-z]:[\\/]|/(?:home|users|mnt|tmp)/")

    def cli(self, command, status=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                result = main(command.split())
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, status, (command, err.getvalue()))
        self.plain(out.getvalue() + err.getvalue())
        if status:
            self.assertFalse(out.getvalue())
            self.assertTrue(err.getvalue().strip())
            return err.getvalue()
        self.assertFalse(err.getvalue())
        return out.getvalue()

    def query(self, command):
        return json.loads(self.cli(command + " --json"))


class LoaderTests(QueryCase):
    def test_resources(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("*.json", config["tool"]["setuptools"]["package-data"][data.__name__])
        for table in ("plants", "zombies", "mechanics", "topics", "avz_reference"):
            path = resources.files(data).joinpath(table + ".json")
            raw = json.loads(path.read_text(encoding="utf-8"))
            load = getattr(data, "load_" + table)
            self.assertEqual(load(), raw.get("entries", raw))
            self.assertIs(load(), load())

    def test_conservation(self):
        entities = data.load_plants() + data.load_zombies() + data.load_mechanics()
        for row in entities:
            self.assertIs(data.get_entity(row["slug"].upper()), row)
            names = [row["slug"], *row["name"].values(), *row["aliases"]]
            if row.get("avz"):
                names.append(row["avz"])
            for name in names:
                self.assertIn(row, data.resolve_entities(name.swapcase()), name)

    def test_shared_constants(self):
        self.assertEqual(physics.ICE_CD, data.get_entity("ice_shroom")["cd"])
        self.assertEqual(physics.COFFEE_LEAD, data.mechanic("coffee_wake") +
                         data.get_entity("ice_shroom")["lead"] - 1)
        self.assertEqual(physics.ASH_DAMAGE, combat.ASH_DAMAGE)
        self.assertEqual(physics.DEFAULT_BLAST, (data.mechanic("blast_radius_cob"), 1))
        self.assertEqual(physics.DOOM_BLAST, (data.mechanic("blast_radius_doom"), 3))
        self.assertEqual(physics.SPEED["pole"], (0.66, 0.68, 36))
        self.assertEqual(physics.SPEED["garg"], (0.23, 0.37, 48))
        for slug, enemy in (("football", combat.FOOTBALL), ("giga", combat.GIGA),
                            ("zomboni", combat.ZOMBONI)):
            self.assertEqual(enemy.hp, data.zombie_hp(slug))
            self.assertEqual(enemy.spawn, physics.spawn(slug, 1)[0])
            self.assertEqual(enemy.defense, physics.BOX[slug][::2])
            self.assertIsInstance(enemy.speed, float)
        self.assertEqual(combat.FOOTBALL.speed, physics.SPEED["football"][1])
        self.assertEqual(combat.GIGA.speed, physics.SPEED["giga"][1])

    def test_source_hygiene(self):
        package = ROOT / "src" / data.__package__.split(".")[0]
        paths = [*package.glob("agent/*.py"), *package.glob("data/*.py"),
                 package / "compiler/physics.py", package / "analyzer/combat.py",
                 package / "cli.py", Path(__file__), Path(__file__).with_name("test_calc_cli.py")]
        for path in paths:
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertFalse(text.startswith("\ufeff"))
                self.plain(text)


class GuideTests(QueryCase):
    def test_brief(self):
        text = self.cli("brief")
        self.assertIn(len(text.splitlines()), range(70, 91))
        for key in ("601 cs", "401 + 200 cs", "3475 cs", "373/378", "359~392", "RoofFire 387",
                    "100 cs", "1800 HP", "3000/6000", "半血", "w9/w19", "HugeWaveCountdown() > 0",
                    "AScript()", "ref --topic", "ref --doc", "calc", "avz_auto", "help"):
            self.assertIn(key, text)
        result = self.query("brief")
        self.assertEqual(result["topics"], data.load_topics())
        for line in result["rules"] + result["routes"]:
            self.assertIn(line, text)

    def test_help(self):
        text = self.cli("help")
        self.assertIn(len(text.splitlines()), range(50, 81))
        for name in ("brief", "lineup", "analyze", "check-plan", "plan", "gen-script",
                     "check-script", "run", "diagnose", "ref", "calc", "avz", "help pvzt",
                     "help rhythm", "avz help", "ref --topics"):
            self.assertIn("avz-agent " + name, text)
        self.assertIn("rhythm", self.cli("help unknown", 2))

    def test_pvzt_example(self):
        text = self.cli("help pvzt")
        for key in ("scene", "lineup", "len", "slots", "temp_ice", "w1~7%3", "cycle",
                    "PP", "EE", "I*", "CORAL", "C:", "X", "&", "+N"):
            self.assertIn(key, text)
        example = text.split("范例\n")[1]
        self.assertEqual(len(example.splitlines()), 15)
        plan = WavePlan.from_pvzt(example)
        self.assertEqual(len(plan.waves), 20)
        self.assertFalse(check_plan(plan).errors)

    def test_rhythm(self):
        text = self.cli("help rhythm")
        for key in ("P5-750", "D4", "D5", "D6", "ch4", "ch5", "ch6", "601", "401 + 200",
                    "3475", "599"):
            self.assertIn(key, text)


class RefTests(QueryCase):
    def test_batch(self):
        text = self.cli("ref sunflower 红眼 3475")
        for word in ("向日葵", "hp=6000", "value=3475"):
            self.assertIn(word, text)
        rows = self.query("ref giga 白眼 --fields HP AvZ speed")
        self.assertEqual([r["hp"] for r in rows], [6000, 3000])
        self.assertEqual(set(rows[0]), {"slug", "hp", "avz", "speed"})

    def test_per_item(self):
        rows = self.query("ref giga:Hp+aVz sunflower 玉米炮:interval -f SUN")
        self.assertEqual(rows, [{"slug": "giga", "hp": 6000, "avz": "AGIGA_GARGANTUAR"},
                                {"slug": "sunflower", "sun": data.get_entity("sunflower")["sun"]},
                                {"slug": "cob_cannon", "interval": 3475}])
        self.assertIn("speed", self.query("ref sunflower:sun 红眼")[1])

    def test_reverse(self):
        for token, slug in (("红眼", "giga"), ("AGIGA_GARGANTUAR", "giga"), ("gIgA", "giga"),
                            ("D", "cob_cannon"), ("p", "cob_cannon"), ("I*", "ice_shroom"),
                            ("N", "doom_shroom"), ("C:puff", "puff_shroom"), ("3475", "cob_cd"),
                            ("601", "wave_min"), ("1800", "ash_damage"), ("伽刚", "garg")):
            self.assertIn(slug, [row["slug"] for row in self.query("ref " + token)], token)
        self.assertEqual(self.query("ref 垫材"), self.query("ref FODDER"))
        self.assertEqual(len(self.query("ref 垫材")), 7)
        self.assertEqual(len(self.query("ref 1800")), 2)

    def test_all_topics(self):
        self.assertEqual(self.query("ref --topics"), data.load_topics())
        index = self.cli("ref --topics")
        self.assertIn(index, self.cli("brief"))
        for topic in data.load_topics():
            for field in ("slug", "title", "summary"):
                self.assertIn(topic[field], index)
            for cmd in topic["recommended_commands"]:
                self.assertIn(cmd, index)
                self.assertTrue(self.cli(cmd.removeprefix("avz-agent ")))
            rows = self.query("ref --topic " + topic["slug"] + " -f sun cd interval lead")
            self.assertEqual([row["slug"] for row in rows], topic["entries"])
            self.assertTrue(all(set(r) == {"slug", "sun", "cd", "interval", "lead"} for r in rows))

    def test_errors(self):
        self.assertIn("sunflower", self.cli("ref peashooter sunflower", 2))
        for args in ("", "giga:nope", "giga:hp+", "giga -f invalid", "--topic bogus",
                     "giga --topics", "--topic ash_and_cob giga", "--topics --topic giants_and_imp",
                     "--doc 轨道 giga", "--doc --topic ash_and_cob", "--doc nonexistent_xyz_heading"):
            self.cli("ref " + args, 2)

    def test_doc_line_ranges(self):
        toc = self.query("ref --doc")
        self.assertTrue(toc)
        for sec in toc:
            path = ROOT / sec["path"]
            self.assertTrue(path.is_file(), sec["path"])
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(sec["start"], 1)
            self.assertLessEqual(sec["start"], sec["end"])
            self.assertLessEqual(sec["end"], len(lines))
            self.assertEqual(sec["range"], f"L{sec['start']}-L{sec['end']}")
            first = lines[sec["start"] - 1].lstrip()
            self.assertTrue(first.startswith("#" * sec["level"] + " "), (sec, first))
            self.assertIn(sec["heading"], first)
        orbit = self.query("ref --doc 轨道")
        self.assertTrue(any("03-orbit-and-rhythm-theory.md" in s["path"] for s in orbit))
        text = self.cli("ref --doc 轨道")
        self.assertIn("L", text)
        self.assertIn("03-orbit-and-rhythm-theory.md", text)
        indexed_paths = {s["path"] for s in toc}
        for required in (
            "docs/avz-auto-guide.md",
            "docs/cli-query-guide.md",
            "docs/architecture.md",
            "docs/algorithms/ir-and-envelope.md",
            "docs/knowledge/lineups/01-beginner-basics.md",
        ):
            self.assertIn(required, indexed_paths)
        # Body fallback finds symbols not in heading titles.
        body_hit = self.query("ref --doc HugeWaveCountdown")
        self.assertTrue(body_hit)


class AvzTests(QueryCase):
    def test_help_and_templates(self):
        guide = self.cli("avz help")
        for term in ("C++20", "AScript", "AConnect", "ATime", "aCobManager", "ACard",
                     "1 起", "0 起", "续档", "HugeWaveCountdown() > 0"):
            self.assertIn(term, guide)
        listing = self.cli("avz template")
        rows = data.load_avz_reference()["templates"]
        self.assertEqual([r["slug"] for r in self.query("avz template")], [r["slug"] for r in rows])
        for row in rows:
            self.assertIn(row["slug"], guide)
            self.assertIn(row["slug"], listing)
            command = "avz template " + row["slug"]
            self.assertEqual(self.cli(command).strip(), row["code"].strip())
            self.assertEqual(self.query(command), row)
        self.cli("avz template unknown", 2)

    def test_api(self):
        for keyword in ("aRemovePLANT", "铲除植物", "兜底"):
            rows = self.query("avz api " + keyword)
            self.assertIn("ARemovePlant", [r["symbol"] for r in rows])
        for api in data.load_avz_reference()["apis"]:
            text = self.cli("avz api " + api["symbol"])
            for item in (api["signature"], api["header"], api["purpose"], *api["pitfalls"]):
                self.assertIn(item, text)
        self.assertIn("ACard", self.cli("avz api not_an_api", 2))
