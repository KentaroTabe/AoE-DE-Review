"""合成した絵で、画面の読み取りとグラフの読み取りを確かめる。"""
import json
import unittest
from pathlib import Path

import numpy as np

from aoe_review import extract, glyphs, hud, minimap, popgraph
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
        self.art = dict(self.lib.art())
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
                r = hud.read_queue(self.draw([(key, progress, "normal")]), self.c, self.lib.art())[0]
                self.assertEqual(len(r), 1, key)
                self.assertEqual(same.get(r[0]["icon"]), key)
                self.assertAlmostEqual(r[0]["progress"], progress, delta=0.1)

    def test_waiting_and_order(self):
        a, b = [i["key"] for i in self.lib.items if i["name"] in ("町の人", "軍用象")][:2]
        r = hud.read_queue(self.draw([(a, 0.3, "normal"), (b, 0, "waiting")]), self.c, self.lib.art())[0]
        self.assertEqual([t["icon"] for t in r], [a, b])
        self.assertEqual([t["state"] for t in r], ["normal", "waiting"])

    def test_background_alone_is_not_a_slot(self):
        self.assertEqual(hud.read_queue(self.draw([]), self.c, self.lib.art())[0], [])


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
