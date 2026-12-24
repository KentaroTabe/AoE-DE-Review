import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from aoe_review import analyze, media, postgame, serve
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
