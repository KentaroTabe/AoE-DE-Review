import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from aoe_review import analyze, extract, media, pregame

CONF = json.loads(analyze.CONFIG.read_text(encoding="utf-8"))
SETUP = CONF["setup"]


def screen(tab, mark=0):
    """設定画面のまねごと。開いているタブだけを明るくする。"""
    img = np.full((1080, 1920, 3), SETUP["closed_rgb"], np.uint8)
    if tab:
        x, y, w, h = SETUP["tabs"][tab]
        img[y:y + h, x:x + w] = SETUP["open_rgb"]
    img[0, 0] = mark
    return img


class Screens(unittest.TestCase):
    def test_the_open_tab_is_the_bright_one(self):
        self.assertEqual(pregame.open_tab(screen("設定"), SETUP), "設定")
        self.assertEqual(pregame.open_tab(screen("追加設定"), SETUP), "追加設定")
        self.assertIsNone(pregame.open_tab(screen(None), SETUP))

    def test_a_plain_bright_screen_is_not_the_setup(self):
        self.assertIsNone(pregame.open_tab(np.full((1080, 1920, 3), SETUP["open_rgb"], np.uint8), SETUP))

    def test_the_waiting_screen_with_uneven_background_is_not_the_setup(self):
        img = np.full((1080, 1920, 3), SETUP["open_rgb"], np.uint8)
        img[:, 1560:] = (205, 170, 125)         # 羊皮紙の右側は少し暗い
        self.assertIsNone(pregame.open_tab(img, SETUP))

    def test_the_last_look_at_each_tab_is_kept(self):
        frames = [(0, screen("設定", 1)), (1, screen("追加設定", 2)), (2, screen("設定", 3)), (3, screen(None, 4))]
        got = pregame.last_of_each_tab(frames, SETUP)
        self.assertEqual([(tab, t, int(img[0, 0, 0])) for tab, t, img in got], [("設定", 2, 3), ("追加設定", 1, 2)])


class Fields(unittest.TestCase):
    def words(self, *rows):
        s = SETUP["scale"]
        return [(x * s, y * s, 0.5, t) for x, y, t in rows]

    def test_labels_are_matched_to_the_value_on_the_same_line(self):
        w = self.words((280, 194, "250"), (180, 194, "人口の上限"), (170, 155, "マップの種頻"), (278, 154, "流域"))
        self.assertEqual(pregame.fields(w, SETUP), [("マップの種類", "流域"), ("人口の上限", "250")])

    def test_unknown_labels_and_missing_values_stay_visible(self):
        w = self.words((180, 40, "まったく別の項目"), (300, 300, "はみ出した値"))
        self.assertEqual(pregame.fields(w, SETUP), [("まったく別の項目", None)])


class Cuts(unittest.TestCase):
    def test_segments_start_on_the_unit(self):
        c = extract.cuts_of(4546, 4, 100)
        self.assertEqual((c[0], c[-1], len(c)), (0, 4546, 5))
        self.assertTrue(all(v % 100 == 0 for v in c[:-1]))

    def test_short_videos_have_no_empty_segments(self):
        self.assertEqual(extract.cuts_of(150, 4, 100), [0, 100, 150])
        self.assertEqual(extract.cuts_of(30, 4, 100), [0, 30])


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg が無い")
class Record(unittest.TestCase):
    def test_map_video_is_as_long_as_the_recording_and_joins_without_gaps(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "src.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=60:d=4", "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264", "-preset", "ultrafast", str(src)], check=True)
            region, v = CONF["regions"]["minimap"], dict(CONF["minimap"]["video"], preset="ultrafast")
            for k, (start, count) in enumerate(((0, 4), (2, 4))):
                frames = list(media.stream(src, CONF, start, count, 2, {"minimap": region}, (1920, 1080), (region, v, d / f"{k}.mp4")))
                self.assertEqual(len(frames), 4)
            self.assertEqual(media.start_sound(src, d / "sound.m4a", v["audio_kbps"]).wait(), 0)
            media.join([d / "0.mp4", d / "1.mp4"], d / "map.mp4", d / "sound.m4a")
            self.assertTrue(media.has_audio(d / "map.mp4"))
            self.assertIsNone(media.start_sound(d / "0.mp4", d / "none.m4a", v["audio_kbps"]))      # 音の無い録画
            media.join([d / "0.mp4", d / "1.mp4"], d / "silent.mp4")
            self.assertFalse(media.has_audio(d / "silent.mp4"))
            r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-count_frames", "-show_entries",
                                "stream=width,height,nb_read_frames,duration", "-of", "json", str(d / "map.mp4")], capture_output=True, text=True, check=True)
            s = json.loads(r.stdout)["streams"][0]
            self.assertEqual((s["width"], s["height"], int(s["nb_read_frames"])), (*region[2:], 4 * v["fps"]))
            self.assertAlmostEqual(float(s["duration"]), 4, delta=0.05)
            # i 番目の読みは、動画の (i + SAMPLE_AT) / 2 秒の画面と同じ
            for i, f in enumerate(frames, 4):
                r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(d / "map.mp4"), "-vf", f"select=eq(n\\,{int((i + analyze.SAMPLE_AT) / 2 * v['fps'])})", "-frames:v", "1",
                                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True)
                shown = np.frombuffer(r.stdout, np.uint8).reshape(f["minimap"].shape).astype(int)
                self.assertLess(np.abs(shown - f["minimap"]).mean(), 6)


if __name__ == "__main__":
    unittest.main()
