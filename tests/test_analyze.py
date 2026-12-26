import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

from aoe_review import analyze, import_icons, media, postgame, serve
from aoe_review.icons import Library


class Clock(unittest.TestCase):
    def test_smooth_and_offset(self):
        game, first, last = analyze.game_clock([None, 10, 10, 11, 11, 12, None], 2)
        self.assertEqual((first, last), (1, 5))
        self.assertEqual(game.tolist(), [10, 10.5, 11, 11.5, 12])


class Start(unittest.TestCase):
    def test_values_before_the_clock_moves(self):
        n = {"food": [None, "200", "100"], "wood": [None, "200", "200"], "gold": [None, "0", "0"], "stone": [None, "150", "150"], "pop": [None, "3/4", "3/4"]}
        self.assertEqual(analyze.start_values(n, 2), {"food": "200", "wood": "200", "gold": "0", "stone": "150", "pop": "3/4"})
        self.assertEqual(analyze.start_values(n, 0)["food"], None)


class Version(unittest.TestCase):
    def test_old_results_are_analyzed_again(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(analyze.up_to_date(d))
            for version, ok in ((1, False), (analyze.VERSION, True)):
                (Path(d) / "data.json").write_text(json.dumps({"version": version}))
                self.assertEqual(analyze.up_to_date(d), ok)


class Board(unittest.TestCase):
    def row(self, **teams):
        return {p: (100, t, 1, 0, False) for p, t in teams.items()}

    def test_teams_from_equal_averages(self):
        scores = [self.row(a=50 + i, b=80, c=50 + i, d=80) for i in range(20)]
        t = analyze.teams_of(scores, ["a", "b", "c", "d"])
        self.assertEqual(t["a"], t["c"])
        self.assertEqual(t["b"], t["d"])
        self.assertNotEqual(t["a"], t["b"])

    def test_unseen_player_joins_the_one_with_an_absent_partner(self):
        scores = [{"1": (50, 60, 1, 0, False), "2": (70, 60, 1, 0, False), "8": (90, 80, 1, 0, False)}] * 5
        self.assertEqual(analyze.teams_of(scores, ["1", "2", "7", "8"]), {"1": 1, "2": 1, "7": 2, "8": 2})
        scores = [{"1": (50, 60, 1, 0, False), "2": (70, 60, 1, 0, False), "8": (80, 80, 1, 0, False)}] * 5       # 8 は1人のチーム
        self.assertEqual(len(set(analyze.teams_of(scores, ["1", "2", "7", "8"]).values())), 3)

    def test_techs_include_the_one_held_at_the_start(self):
        ev = [{"kind": k, "icon": i} for k, i in (("done", "a"), ("done", "t"), ("canceled", "t"), ("done", "u"), ("done", "b"), ("done", "?"))]
        self.assertEqual(analyze.count_techs(ev, {"a": "age", "t": "tech", "u": "unit", "b": "building"}, 1), 3)
        self.assertEqual(analyze.count_techs([], {}, 1), 1)

    def test_techs_in_the_table_after_the_match(self):
        total = {"title": "統計 サマリー", "table": {"columns": ["戦闘", "テクノロジー"], "rows": {"1": ["544", "94"]}}}
        tech = {"title": "統計 テクノロジー", "table": {"columns": ["テクノロジー", "総合得点"], "rows": {"1": ["22", "94"], "2": [None, "40"]}}}
        self.assertEqual([analyze.table_techs([{"title": None, "table": None}, total, tech], p) for p in "123"], [22, None, None])
        self.assertIsNone(analyze.table_techs([total], "1"))

    def test_score_share_stops_at_elimination(self):
        s = [{"1": 0, "2": 0}] * 4 + [{}] + [{"1": 0}] * 5
        self.assertEqual([analyze.score_seen(s, "2", g) for g in (5, None)], [1.0, 0.44])

    def test_civilization_names_are_pulled_to_the_list(self):
        conf = {"civilizations": ["パルミュラ", "シャン", "朝鮮"], "civilization_match": 0.6}
        self.assertEqual([analyze.civilization(t, conf) for t in ("バルミュラ", "シヤン", "朝鮮", "未知の国")], ["パルミュラ", "シャン", "朝鮮", "未知の国"])

    def test_timeline_names_by_color(self):
        palette = {"4": [155, 110, 5], "5": [245, 150, 15], "7": [155, 0, 235]}
        img = np.full((180, 200, 3), 55, np.uint8)
        for y, c in ((20, palette["5"]), (50, palette["5"]), (90, palette["4"]), (120, palette["4"]), (160, palette["7"])):
            img[y - 5:y + 5, 100:112] = c
            img[y - 5:y + 5, 112:116] = np.array(c) // 2 + 60          # 字の縁
        words = [(0, y * 3, 1.0, t) for y, t in ((20, "あ"), (50, "シュメール"), (90, "い"), (120, "バビロニア"), (160, "片方だけ"))]
        self.assertEqual(postgame.timeline_names(img, words, palette, 3, 70, 60), {"5": ("あ", "シュメール"), "4": ("い", "バビロニア")})

    def test_elimination_needs_a_lasting_mark(self):
        mark = [False] * 5 + [True] + [False] * 10 + [True] * 20
        scores = [{"1": (1, 1, 1, 0, m)} for m in mark]
        self.assertEqual(analyze.eliminated_at(scores, "1", 10), 16)
        self.assertIsNone(analyze.eliminated_at(scores[:16], "1", 10))

    def test_age_ignores_a_single_misread(self):
        self.assertEqual(analyze.steps_only([1, 1, 4, 1, 2, 2, 2, 2]), [1, 1, 1, 1, 2, 2, 2, 2])

    def test_hold_and_runs(self):
        self.assertEqual(analyze.hold([None, 3, None, 4]), [None, 3, 3, 4])
        self.assertEqual(analyze.runs([0, 1, 1, 0, 1]), [(1, 3), (4, 5)])


class Icons(unittest.TestCase):
    def test_same_name_means_same_icon(self):
        with tempfile.TemporaryDirectory() as d:
            lib = Library(d)
            a = lib.add(np.zeros((31, 32, 3)), "tech", "石壁", True)
            b = lib.add(np.full((31, 32, 3), 90), "tech")
            self.assertEqual(lib.canonical(), {a: a, b: b})
            lib.rename(b, "石壁")
            lib.save()
            self.assertEqual(Library(d).canonical(), {a: a, b: a})


class ImportIcons(unittest.TestCase):
    def test_pictures_become_named_tiles_once(self):
        conf = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))["queue"]
        rng = np.random.default_rng(0)
        with tempfile.TemporaryDirectory() as d:
            for group, name, size in (("unit", "投石機", 80), ("unit", "町の人", 80), ("tech", "投石機", 42), ("tech", "車", 42), ("tech", "鉄の時代", 42)):
                p = Path(d, "src", group)
                p.mkdir(parents=True, exist_ok=True)
                Image.fromarray(rng.integers(0, 255, (size, size, 3), np.uint8)).save(p / f"{name}.png")
            lib = Library(Path(d, "lib"))
            self.assertEqual(len(import_icons.add_all(lib, Path(d, "src"), conf)), 6)
            self.assertEqual({(i["kind"], i["name"]) for i in lib.items}, {("unit", "投石機"), ("villager", "町の人"), ("tech", "投石機(改良)"), ("tech", "車"), ("age", "鉄の時代")})
            self.assertEqual(import_icons.add_all(lib, Path(d, "src"), conf), [])
            tile = import_icons.as_tile(Image.open(Path(d, "src/tech/車.png")), conf["catalog"]["tech"], conf["box"])
            self.assertTrue(np.array_equal(tile, np.asarray(Image.open(Path(d, "src/tech/車.png")), np.float32)[5:36, 6:38]))


class Server(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.old = serve.MATCHES
        serve.MATCHES = root / "matches"
        d = serve.MATCHES / "0123456789"
        d.mkdir(parents=True)
        (root / "v.mp4").write_bytes(bytes(range(100)))
        (root / "secret.txt").write_text("x")
        (d / "source.json").write_text(json.dumps({"video": str(root / "v.mp4")}))
        self.server = serve.make_server(0)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        serve.MATCHES = self.old
        self.tmp.cleanup()

    def call(self, path, body=None, **headers):
        r = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(r) as f:
                return f.status, f.read(), f.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read(), e.headers

    def test_openings_skip_results_of_an_old_shape(self):
        (serve.MATCHES / "0123456789" / "data.json").write_text(json.dumps({"version": 1}))
        self.assertEqual([json.loads(self.call("/api/openings/" + g)[1]) for g in ("bronze", "iron")], [[], []])
        self.assertEqual(self.call("/api/openings/stone")[0], 404)

    def test_video_range(self):
        s, b, h = self.call("/match/0123456789/video", Range="bytes=10-19")
        self.assertEqual((s, b, h["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/100"))
        self.assertEqual(self.call("/match/0123456789/video", Range="bytes=-5")[1], bytes(range(95, 100)))
        self.assertEqual(self.call("/match/0123456789/video", Range="bytes=100-")[0], 416)

    def test_deleted_recording_is_reported(self):
        d = serve.MATCHES / "0123456789"
        self.assertTrue(serve.recording(d))
        (d.parent.parent / "v.mp4").unlink()
        self.assertIsNone(serve.recording(d))
        self.assertEqual(self.call("/match/0123456789/video")[0], 404)

    def test_busy_port_moves_to_the_next(self):
        other = serve.make_server(self.server.server_port, 20)
        self.assertGreater(other.server_port, self.server.server_port)
        other.server_close()
        with self.assertRaises(OSError):
            serve.make_server(self.server.server_port)

    def test_files_outside_are_not_served(self):
        for p in ("/match/0123456789/../../secret.txt", "/../aoe_review/config.json", "/match/0123456789/..", "/icons/../config.json"):
            self.assertEqual(self.call(p)[0], 404, p)

    def test_other_hosts_and_origins_are_refused(self):
        self.assertEqual(self.call("/api/matches", Host="example.com")[0], 403)
        self.assertEqual(self.call("/match/0123456789/notes", [], Origin="http://example.com")[0], 403)

    def test_notes_round_trip(self):
        note = [{"t": 12.5, "text": "ここで上限"}]
        self.assertEqual(self.call("/match/0123456789/notes", note, Origin=self.base)[0], 200)
        self.assertEqual(json.loads(self.call("/match/0123456789/notes")[1]), note)
        self.assertEqual(self.call("/match/0123456789/notes", [{"t": "あ", "text": ""}])[0], 400)


class Ocr(unittest.TestCase):
    """文字認識の補助プログラムを、代わりのスクリプトで置き換えて確かめる。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.images = [self.dir / "a.png", self.dir / "b.png"]
        for p in self.images:
            p.write_bytes(p.name.encode())

    def tool(self, body):
        exe = self.dir / "tool"
        exe.write_text("#!/bin/sh\n" + body)
        exe.chmod(0o755)
        return exe

    def run_ocr(self, exe, timeout=20):
        return media.ocr(exe, self.images, self.dir / "ocr.json", timeout)

    def test_result_is_kept_for_the_next_time(self):
        exe = self.tool("""for p in "$@"; do printf '%s\\t10\\t20\\t0.5\\t統計\\n%s\\tdone\\n' "$p" "$p"; done\n""")
        first = self.run_ocr(exe)
        self.assertEqual(first, ({str(p): [(10, 20, 0.5, "統計")] for p in self.images}, 0))
        self.assertEqual(self.run_ocr(None), first)

    def test_timeout_keeps_only_finished_images(self):
        exe = self.tool("""printf '%s\\t1\\t2\\t1\\tx\\n%s\\tdone\\n%s\\t1\\t2\\t1\\ty\\n' "$1" "$1" "$2"; exec sleep 30\n""")
        words, unread = self.run_ocr(exe, 1)
        self.assertEqual(unread, 1)
        self.assertEqual(words[str(self.images[0])], [(1, 2, 1.0, "x")])
        self.assertEqual(words[str(self.images[1])], [])

    def test_without_the_tool_everything_is_unread(self):
        self.assertEqual(self.run_ocr(None)[1], 2)


class Table(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(postgame.to_number("1,234"), 1234)


if __name__ == "__main__":
    unittest.main()
