"""合成した絵で、画面の読み取りとグラフの読み取りを確かめる。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from aoe_review import analyze, extract, glyphs, hud, icons, minimap, popgraph
from aoe_review.icons import Library

CONF = json.loads((Path(hud.__file__).with_name("config.json")).read_text(encoding="utf-8"))


def write_digits(text, group, width=80, pitch=8):
    strip = np.full((1, glyphs.HEIGHT, width), 20, np.float32)
    x = 6
    for c in text:
        t = next(g for k, g in glyphs.TEMPLATES[group] if k == c)
        strip[0, :, x:x + t.shape[1]] = 20 + 200 * t
        x += pitch
    return strip


class Digits(unittest.TestCase):
    def test_every_digit_is_told_apart(self):
        for group in ("value", "worker", "clock"):
            for c in "0123456789":
                if c not in {k for k, _ in glyphs.TEMPLATES[group]}:
                    continue
                s, names = glyphs.match(write_digits(c, group), glyphs.TEMPLATES[group])
                self.assertEqual(glyphs.read_text(s[0], names, 0.6)[0], c, (group, c))

    def test_real_strips_keep_their_last_digit(self):
        """実際の録画で、末尾の桁が落ちていた帯。"""
        cases = json.loads((Path(__file__).parent / "fixtures" / "digits.json").read_text(encoding="utf-8"))
        for c in cases:
            s, names = glyphs.match(np.array([c["rows"]], np.float32), glyphs.TEMPLATES[c["group"]])
            self.assertEqual(glyphs.read_text(s[0], names, c["threshold"])[0], c["text"])

    def test_blank_reads_nothing(self):
        s, names = glyphs.match(np.full((1, 11, 60), 30, np.float32), glyphs.TEMPLATES["value"])
        self.assertEqual(glyphs.read_text(s[0], names, 0.6)[0], "")


class Queue(unittest.TestCase):
    """見本帳の絵を生産欄に置き、塗りを重ねて読ませる。"""

    def setUp(self):
        self.c = CONF["queue"]
        self.lib = Library()
        self.every = self.lib.art() + self.lib.art(catalog=True)
        self.art = dict(self.every)
        self.rng = np.random.default_rng(0)

    def draw(self, slots):
        w, h = CONF["regions"]["queue"][2:]
        q = self.rng.normal(70, 25, (h, w, 3)).clip(0, 255)
        x, y, tw, th = self.c["box"]
        for j, (key, progress, state) in enumerate(slots):
            a = self.art[key].copy()
            lum = a @ np.array([0.3, 0.59, 0.11], np.float32)
            if state == "waiting":
                a = np.stack([lum * 0.5 + 127, lum * 0.5 + 127, lum * 0.45], -1)
            else:
                e = round(progress * tw)
                a[:, :e] = np.stack([lum * 0.9 + 13, lum * 0.3 + 178, lum * 0.9 + 13], -1)[:, :e]
            q[y:y + th, j * self.c["pitch"] + x:j * self.c["pitch"] + x + tw] = a
        return q.astype(np.uint8)[None]

    def test_every_library_icon_is_recognised(self):
        same = self.lib.canonical()
        for key in self.art:
            if same[key] != key:
                continue                      # 待機中の姿だけの見本
            for progress in (0.0, 0.5):
                r = hud.read_queue(self.draw([(key, progress, "normal")]), self.c, self.every)[0]
                self.assertEqual(len(r), 1, key)
                self.assertEqual(same.get(r[0]["icon"]), key)
                self.assertAlmostEqual(r[0]["progress"], progress, delta=0.1)

    def test_waiting_and_order(self):
        a, b = [i["key"] for i in self.lib.items if i["name"] in ("町の人", "軍用象")][:2]
        r = hud.read_queue(self.draw([(a, 0.3, "normal"), (b, 0, "waiting")]), self.c, self.lib.art())[0]
        self.assertEqual([t["icon"] for t in r], [a, b])
        self.assertEqual([t["state"] for t in r], ["normal", "waiting"])

    def test_still_ground_is_not_learned_but_a_growing_slot_is(self):
        """画面が止まっている間の地面を、アイコンとして覚えない。"""
        with tempfile.TemporaryDirectory() as d:
            still = np.concatenate([hud.tiles_of(self.draw([]), self.c)[0, :1]] * 12)
            self.assertEqual(icons.learn(Library(d), still, self.c), [])
            key = next(i["key"] for i in self.lib.items if i["name"] == "車")
            growing = np.concatenate([hud.tiles_of(self.draw([(key, p / 12, "normal")]), self.c)[0, :1] for p in range(12)])
            self.assertEqual(len(icons.learn(Library(d), growing, self.c)), 1)
            named = Library(Path(d, "named"))          # 似た絵が辞書にあれば、その名前が付く
            named.add(self.art[key], "tech", "車", True, catalog=True)
            new = icons.learn(named, growing, self.c)
            self.assertEqual([(i["name"], i["verified"]) for i in named.items if i["key"] in new], [("車", False)])
            self.assertEqual(icons.learn(named, growing, self.c), [])

    def test_catalog_pictures_are_not_used_for_reading(self):
        with tempfile.TemporaryDirectory() as d:
            lib = Library(d)
            a = lib.add(np.zeros((31, 32, 3)), "tech", "石壁", True, catalog=True)
            b = lib.add(np.full((31, 32, 3), 90), "tech", "石壁", True)
            self.assertEqual([k for k, _ in lib.art()], [b])
            self.assertEqual(lib.canonical(), {a: b, b: b})

    def test_background_alone_is_not_a_slot(self):
        self.assertEqual(hud.read_queue(self.draw([]), self.c, self.lib.art())[0], [])


class Resources(unittest.TestCase):
    def test_five_and_six_digits_in_every_resource(self):
        shape = dict(glyphs.TEMPLATES["value"])
        w, h = CONF["regions"]["top"][2:]
        for value in ("7", "2085", "10190", "10250", "99990", "123450"):
            top = np.full((1, h, w, 3), 15, np.uint8)
            for name in analyze.RESOURCES:
                c = CONF["numbers"][name]
                for i, ch in enumerate(value):
                    x = c["x"][0] + 5 + 8 * i
                    g = (shape[ch] * 240).astype(np.uint8)[..., None]
                    top[0, c["y"]:c["y"] + 11, x:x + 7] = np.maximum(top[0, c["y"]:c["y"] + 11, x:x + 7], g)
            read = hud.read_numbers(top, {k: CONF["numbers"][k] for k in analyze.RESOURCES})
            self.assertEqual(read, {k: [value] for k in analyze.RESOURCES})


class ScoreRows(unittest.TestCase):
    """スコア欄の文字の色と取り消し線。"""

    def draw(self, pid, line=0.0, ground=25):
        text = np.zeros((11, 70), np.float32)
        shape = dict(glyphs.TEMPLATES["score"])
        for i, ch in enumerate("605/433"):
            g = shape[ch]
            text[:, 4 + 9 * i:4 + 9 * i + g.shape[1]] = np.maximum(text[:, 4 + 9 * i:4 + 9 * i + g.shape[1]], g / g.max())
        text = np.where(text < 0.7, text * 0.5, text)           # 字の縁は暗く混ざる
        text[6] = np.maximum(text[6], line)
        a = text[..., None]
        return (np.array(CONF["player_colors"][pid]) * a + ground * (1 - a)).clip(0, 255).astype(np.uint8)

    def test_every_player_color_is_told_apart(self):
        for pid in CONF["player_colors"]:
            got = hud.text_color(self.draw(pid), CONF["player_colors"], CONF["score"]["color_distance"], CONF["score"]["color_pixels"])
            self.assertEqual(got, pid)

    def test_a_thin_dark_line_is_still_a_strike(self):
        limit = CONF["score"]["struck_line"]
        for ground in (5, 25, 50):
            for line, want in ((0.0, False), (0.43, True), (0.65, True)):      # 録画で測った線の濃さ
                self.assertEqual(hud.is_struck(self.draw("7", line, ground).max(2), limit), want, (ground, line))
        self.assertFalse(hud.is_struck(np.zeros((11, 0)), limit))


class Homes(unittest.TestCase):
    def test_a_visiting_army_is_not_the_home(self):
        """先に見えた軍ではなく、動かずに残る建物の集まりを拠点とする。"""
        conf = {"every_seconds": 1, "hold_samples": 6, "reach": [12, 6]}
        m = np.zeros((60, 80, 160), np.uint8)
        for t in range(24):
            m[t, 20:26, 20 + 5 * t:32 + 5 * t] = 3          # 先に見えた、歩いている軍
        for x, y in ((120, 50), (128, 54), (124, 58)):
            m[35:, y:y + 3, x:x + 3] = 3                    # あとで見つかった町
        m[25:, 8:11, 20:23] = 3                             # 町より先に見つけた離れの建物
        x, y = minimap.homes(m, [3, 5], conf, 1)[3]
        self.assertTrue(114 <= x <= 138 and 48 <= y <= 64, (x, y))
        self.assertNotIn(5, minimap.homes(m, [3, 5], conf, 1))


class Relabel(unittest.TestCase):
    def test_only_the_named_players_are_read_again(self):
        """直した色の番号だけを地図の動画から読み直し、ほかの番号は元の読みを残す。"""
        w, h = CONF["regions"]["minimap"][2:]
        old = np.zeros((3, h, w), np.uint8)
        old[:, 90:94, 100:104] = 1               # 動画には無いが、触らない番号なので残る
        old[:, 100:104, 200:204] = 7             # 読み直すと消える
        frame = np.zeros((h, w, 3), np.uint8)
        frame[110:114, 150:154] = CONF["minimap"]["colors"]["7"]["rgb"]
        frame[90:94, 250:254] = CONF["minimap"]["colors"]["1"]["rgb"]
        raw = {"fps": CONF["minimap"]["fps"], "clock": [None] * 3,
               "labels": np.packbits(extract._planes(old), axis=-1)}
        with mock.patch.object(extract.media, "stream", return_value=[{"map": frame}] * 3):
            new = extract.unpack_labels(extract.relabel(raw, "map.mp4", {**CONF, "batch_frames": 2}, [7, 8]), w)
        want = np.where(old == 7, 0, old)
        want[:, 110:114, 150:154] = 7
        self.assertTrue(np.array_equal(new, want))


class PopulationGraph(unittest.TestCase):
    def test_shares_ignore_overdrawn_marks(self):
        labels = np.zeros((100, 60), int)
        labels[50:80] = 1
        labels[80:] = 2
        labels[10:20, 25:32] = 2             # 時代のアイコン
        labels[:, 40] = -1                    # 縦線
        self.assertEqual(popgraph.stack_order(labels), [0, 1, 2])
        s = popgraph.shares(labels, [0, 1, 2])
        self.assertTrue(np.allclose(s, [[0.5], [0.3], [0.2]]))

    def test_population_from_own_share(self):
        share = np.tile([[0.25], [0.75]], (1, 101))
        rows = popgraph.populations(share, 100, 0, {t: 50 for t in range(101)}, 50)
        self.assertEqual(rows[1], (50, 200.0, [50.0, 150.0]))

    def test_unknown_when_own_population_is_missing(self):
        rows = popgraph.populations(np.full((2, 101), 0.5), 100, 0, {}, 50)
        self.assertEqual(rows[0][1], None)


def beside(t):
    """敵の建物のすぐ左を上下に動き回る。"""
    return 94, 40 + t * 5 % 12


def visit(t):
    """30〜49コマ目だけ敵のそばに居て、ほかは遠くを動いている。"""
    return beside(t) if 30 <= t < 50 else (20 + t % 30, 44)


class Contacts(unittest.TestCase):
    conf = CONF["minimap"]["contact"]

    def scene(self, move, n=80):
        labels = np.zeros((n, 96, 200), np.uint8)
        labels[:, 40:52, 100:112] = 2         # 動かない敵の建物
        for t in range(n):
            x, y = move(t)
            labels[t, y:y + 4, x:x + 4] = 1
        return labels

    def test_approach_is_found_at_the_right_time_and_place(self):
        found = minimap.contacts(self.scene(visit), {1: 1, 2: 2}, self.conf)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0]["start"], 30, delta=2)
        self.assertAlmostEqual(found[0]["end"], 49, delta=2)
        self.assertAlmostEqual(found[0]["x"], 98, delta=10)
        self.assertEqual(set(found[0]["players"]), {1, 2})

    def test_allies_do_not_count(self):
        self.assertEqual(minimap.contacts(self.scene(beside), {1: 1, 2: 1}, self.conf), [])

    def test_static_neighbours_do_not_count(self):
        self.assertEqual(minimap.contacts(self.scene(lambda t: (94, 44)), {1: 1, 2: 2}, self.conf), [])

    def test_small_static_dot_is_not_a_player(self):
        labels = self.scene(beside)
        labels[labels == 2] = 0
        labels[:, 44:48, 100:104] = 2         # 金鉱ほどの大きさの、動かない似た色
        self.assertEqual(minimap.contacts(labels, {1: 1, 2: 2}, self.conf), [])

    def test_blocks_do_not_change_the_result(self):
        labels = self.scene(visit)
        a = minimap.contacts(labels, {1: 1, 2: 2}, self.conf)
        b = minimap.contacts(labels, {1: 1, 2: 2}, dict(self.conf, block=17))
        self.assertEqual(a, b)

    def test_solid_drops_thin_lines(self):
        m = np.zeros((1, 10, 10), np.uint8)
        m[0, 2] = 1
        m[0, 5:7, 3:5] = 1
        out = minimap.solid(m, [1], 2)
        self.assertEqual(out.sum(), 4)

    def test_label_packing_round_trip(self):
        a = np.random.default_rng(0).integers(0, 9, (3, 20, 41)).astype(np.uint8)
        packed = np.packbits(extract._planes(a), axis=-1)
        self.assertTrue((extract.unpack_labels(packed, 41) == a).all())


if __name__ == "__main__":
    unittest.main()
