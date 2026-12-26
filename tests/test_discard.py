import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aoe_review import __main__ as main, analyze, discard

CONF = {"delete_after_analysis": True, "duration_slack_seconds": 2, "max_unread": 0.2, "min_score_share": 0.5, "retries": 1}


class Discard(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.out = Path(t.name) / "out"
        self.out.mkdir()
        self.video = Path(t.name) / "rec.mp4"
        self.video.write_bytes(b"x" * 10)
        (self.out / "setup0.jpg").write_bytes(b"x")
        self.save({"samples": 100, "missing": {"food": 0, "idle": 20}})
        self.raw = {"clock": [1, 2], "scores": [{}, {}], "stills": {}}
        self.length = {"rec.mp4": 100, "map.mp4": 99.5}
        self.audio = {"rec.mp4": True, "map.mp4": True}
        self.said = []
        for name, f in (("extract.load", lambda p: self.raw), ("media.probe", lambda p: {"duration": self.length[Path(p).name]}),
                        ("media.has_audio", lambda p: self.audio[Path(p).name])):
            m = mock.patch("aoe_review.discard." + name, side_effect=f)
            m.start()
            self.addCleanup(m.stop)
        self.before = discard.stamp(self.video)

    def save(self, quality):
        quality = {"players": [2, 2], "unnamed": [], "score_seen": {"1": 1.0, "2": 0.6}, **quality}
        (self.out / "data.json").write_text(json.dumps({"setup": [{"file": "setup0.jpg"}], "post": [], "quality": quality}))

    def run_it(self):
        return discard.discard(self.video, self.before, self.out, CONF, self.said.append)

    def kept(self, reason):
        self.assertFalse(self.run_it())
        self.assertTrue(self.video.exists())
        self.assertIn(reason, self.said[-2])

    def test_complete_result_removes_only_the_recording(self):
        self.assertTrue(self.run_it())
        self.assertFalse(self.video.exists())
        self.assertTrue((self.out / "data.json").exists())

    def test_silent_recording_needs_no_sound(self):
        self.audio = {"rec.mp4": False, "map.mp4": False}
        self.assertTrue(self.run_it())

    def test_kept_while_still_being_recorded(self):
        self.video.write_bytes(b"x" * 20)
        self.kept("書き換わった")

    def test_kept_when_map_is_short(self):
        self.length["map.mp4"] = 90
        self.kept("長さ")

    def test_kept_when_sound_is_lost(self):
        self.audio["map.mp4"] = False
        self.kept("音声")

    def test_kept_when_a_still_is_missing(self):
        (self.out / "setup0.jpg").unlink()
        self.kept("setup0.jpg")

    def test_kept_when_many_numbers_are_unread(self):
        self.save({"samples": 100, "missing": {"food": 21, "idle": 0}})
        self.kept("food")

    def test_kept_when_a_player_is_missed(self):
        ok = {"samples": 100, "missing": {}}
        self.save({**ok, "players": [7, 8]})
        self.kept("8 人のはず")
        self.save({**ok, "unnamed": ["3"]})
        self.kept("名前と文明")
        self.save({**ok, "score_seen": {"1": 0.35}})
        self.kept("スコア欄")
        self.save({**ok, "players": [6, None]})       # 設定画面が映っていない録画
        self.assertTrue(self.run_it())

    def test_kept_when_readings_are_incomplete(self):
        del self.raw["stills"]
        self.kept("そろっていない")

    def test_kept_when_result_cannot_be_checked(self):
        (self.out / "data.json").write_text("{")
        self.kept("確かめられない")

    def test_kept_recording_is_retried_once_then_waits_for_a_new_tool(self):
        bad = {"samples": 100, "missing": {}, "unnamed": ["3"]}
        self.save(bad)
        with mock.patch("aoe_review.discard.tool_mark", return_value="a"):
            self.assertFalse(self.run_it())
            self.assertTrue(discard.should_retry(discard.held(self.out), 1))
            discard.discard(self.video, self.before, self.out, CONF, self.said.append, again=True)      # 同じ回の確かめ直しは数えない
            self.assertTrue(discard.should_retry(discard.held(self.out), 1))
            self.assertFalse(self.run_it())
            self.assertFalse(discard.should_retry(discard.held(self.out), 1))
        with mock.patch("aoe_review.discard.tool_mark", return_value="b"):
            self.assertTrue(discard.should_retry(discard.held(self.out), 1))
            self.save({**bad, "unnamed": []})
            self.assertTrue(self.run_it())
        self.assertFalse(self.video.exists())
        self.assertIsNone(discard.held(self.out))

    def test_tool_mark_follows_the_program_but_not_learned_icons(self):
        d = self.out / "tool"
        (d / "icons").mkdir(parents=True)
        (d / "config.json").write_text("1")
        a = discard.tool_mark(d)
        (d / "icons" / "library.json").write_text("[]")
        self.assertEqual(discard.tool_mark(d), a)
        (d / "config.json").write_text("2")
        self.assertNotEqual(discard.tool_mark(d), a)


class Retry(unittest.TestCase):
    """開いたときに、どの録画を解析するか。"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        self.matches = self.root / "matches"
        self.video = self.root / "rec.mp4"
        self.video.write_bytes(b"x" * 10)
        self.out = self.matches / analyze.match_id(self.video)

    def analyzed(self, held):
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "data.json").write_text(json.dumps({"version": analyze.VERSION}))
        if held:
            discard.hold(self.out, self.video, discard.stamp(self.video), ["読めない"])

    def test_new_and_held_recordings_only(self):
        go = lambda **k: main.pending([self.video], self.matches, 1, **k)
        self.assertEqual(go(), [self.video])
        self.analyzed(False)                          # --keep で残した録画は触らない
        self.assertEqual(go(), [])
        self.analyzed(True)
        self.assertEqual(go(), [self.video])
        self.analyzed(True)                           # 解析し直しても同じだった
        self.assertEqual(go(), [])
        self.assertEqual(go(asked=True), [self.video])

    def test_held_recording_elsewhere_is_found_unless_rewritten(self):
        self.analyzed(True)
        self.assertEqual(main.held_videos(self.matches), [self.video])
        self.video.write_bytes(b"y" * 20)
        self.assertEqual(main.held_videos(self.matches), [])
        self.video.unlink()
        self.assertEqual(main.held_videos(self.matches), [])


if __name__ == "__main__":
    unittest.main()
