"""Independent wire fixtures and offline coverage of all six maps."""

import base64
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agents_vs_zombies.cli import main
from agents_vs_zombies.parser import (encode_lineup_code, encode_lineup_string, parse_lineup,
                              render_lineup_grid)

SETUPS = Path(
    os.environ.get("AVZ_AGENT_SETUPS_YML")
    or os.environ.get("AGENT_PVZ_SETUPS_YML")
    or ROOT / "external/pvztoolkit/misc/setups.yml"
)


def wire(payload, rs=0, suffix=b""):
    data = zlib.compress(payload, 9) + suffix + bytes([rs])
    return base64.b64encode(bytes(x ^ 84 for x in data)).decode()


class TestLineupCodec(unittest.TestCase):
    def assert_roundtrip(self, board):
        for encoder in (encode_lineup_code, encode_lineup_string):
            self.assertEqual(parse_lineup(encoder(board)), board)
        self.assertEqual(json.loads(json.dumps(board.to_dict())), board.to_dict())

    def test_scenes(self):
        for n, (scene, code) in enumerate((
            ("PE", "LI7HCJMUXyREz3RUN9NV3XY="), ("FE", "LI7HCJsUXyREz3RUN6ZV3nc="),
            ("DE", "LI7HCJMUXyTE1VVUE7FV3XQ="), ("NE", "LI7HCJsUXyTE1VVUHGpV3nU="),
            ("RE", "LI7HCJMUXyTE1VVUE7FV3XA="), ("ME", "LI7HCJsUXyTE1VVUHGpV3nE="),
        )):
            with self.subTest(scene=scene):
                board = parse_lineup(code)
                self.assertEqual(board, parse_lineup(
                    f"{n},2A 1 1 0 0 1,2f 5 8 0 0 0,31 2 9 0 0 0,30 1 1 0 0 0,1e 1 1 0 0 1"))
                self.assertEqual((board.scene, board.rows, board.cols, board.rake_row),
                                 (scene, 6 if n < 2 else 5, 9, 2))
                self.assertEqual(board.water_rows, (3, 4) if n < 2 else ())
                self.assertEqual(board.cell(1, 1).plant_awake, bool(n % 2))
                self.assertEqual(board.cob_anchor(5, 8), (5, 8))
                self.assertEqual(board.cob_anchor(5, 9), (5, 8))
                self.assertTrue(board.occupied(5, 9))
                self.assertIsNone(board.cell(5, 9).plant)
                self.assertIn("Cob | >>", render_lineup_grid(board))
                self.assert_roundtrip(board)
                self.assert_roundtrip(parse_lineup(str(n)))

    def test_all_layers_and_urlsafe(self):
        board = parse_lineup("0,10 3 2 0 0 1,e 3 2 1 0 1,1e 3 2 0 0 1,23 3 2 0 0 1,"
                             "30 3 2 0 0 0,21 6 9 0 0 1,32 1 3 0 0 0,0 1 1 0 0")
        self.assertEqual(board.cell(1, 1).plant, 0)
        self.assertEqual(board.cell(1, 3).base, "grave")
        self.assertEqual(board.cell(6, 9).base, "flower_pot")
        self.assertEqual(board.cell(3, 2).base, "lily_pad")
        self.assert_roundtrip(board)
        raw = base64.b64decode(encode_lineup_code(board))
        payload = zlib.decompress(bytes(v ^ 84 for v in raw[:-1]))
        self.assertEqual(payload[38:40], b"\x7f\x3f")
        for code in ("LI43NFTXl1gs1FBXF+RXV8U0cjp9VN/JVlxW", wire(bytes(108), 2)):
            alt = code.replace("+", "-").replace("/", "_")
            self.assertEqual(parse_lineup(code), parse_lineup(alt))
            self.assertEqual(parse_lineup(code), parse_lineup(alt.rstrip("=")))

    def test_cleared_awake_bit_on_non_mushroom(self):
        board = parse_lineup(wire(b"\x00\xb4" + bytes(88)))
        self.assertEqual(board.cell(1, 1).plant, 44)
        self.assertFalse(board.cell(1, 1).plant_awake)
        self.assert_roundtrip(board)
        self.assertTrue(parse_lineup("2,2c 1 1 0 0 0").cell(1, 1).plant_awake)

    def test_invalid(self):
        for raw in ("", "6", "0,", "abc!!", "0,ff 1 1 0 0 0", "0,31 3 4 0 0 0",
                    "2,2f 6 1 0 0 0", "0,2f 1 9 0 0 0", "0,2f 1 8 0 0 0,0 1 9 0 0 0",
                    "2,0 1 1 0 0 0,1 1 1 0 0 0", "0,10 1 1", "0,2 1 0 0 0 0",
                    wire(bytes(90), 6), wire(bytes(90), 96), wire(bytes(108), 50),
                    wire(bytes(90), 2), wire(bytes(180)), wire(bytes(90), suffix=b"x"),
                    wire(bytes(90))[:-5], wire(bytes(90)) + "=", wire(bytes(50000)),
                    wire(b"\x00\xfc" + bytes(88)), wire(b"\x00\x44" + bytes(88))):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_lineup(raw)

    @unittest.skipUnless(SETUPS.is_file(), "Local PvZ Toolkit presets unavailable")
    def test_all_toolkit_setups(self):
        entries = [s.strip() for s in SETUPS.read_text(encoding="utf-8-sig").splitlines()
                   if s.strip() and not s.lstrip().startswith("#")]
        self.assertGreater(len(entries), 0)
        checked = 0
        for line in entries:
            match = re.fullmatch(r'"(.+)"\s*:\s*(.+)', line)
            self.assertIsNotNone(match, line)
            name, code = match.groups()
            with self.subTest(name=name):
                self.assert_roundtrip(parse_lineup(code))
                checked += 1
        self.assertEqual(checked, len(entries))
        # Smoke-test a real preset, preferring the classic PE layouts if present.
        selected = [s for s in entries if "经典八炮" in s or "经典四炮" in s]
        for line in selected or entries[:1]:
            code = line.rsplit(":", 1)[1].strip()
            for args in (["lineup", "decode"], ["analyze"]):
                with redirect_stdout(StringIO()) as output:
                    self.assertEqual(main([*args, code, "--json"]), 0)
                result = json.loads(output.getvalue())
                self.assertEqual(result.get("lineup", result), parse_lineup(code).to_dict())
