import json
import unittest
from pathlib import Path

from aoe_review import opening

CONF = json.loads(Path(opening.__file__).with_name("config.json").read_text(encoding="utf-8"))["opening"]
KINDS = {"v": "villager", "a": "age", "t": "tech"}


def match(bronze=300, end=600):
    """1秒1コマの試合。200秒で道具、bronze 秒で青銅に入る。"""
    game = list(range(end + 1))
    ages = lambda tool, br: [1 + (t >= tool) + (br is not None and t >= br) for t in game]
    span = lambda icon, a, b, wait=(): {"lane": 0, "icon": icon, "start": a, "end": b, "waiting": [list(w) for w in wait], "cap_wait": 0}
    flat = {k: [1] * len(game) for k in ("food", "wood", "gold", "stone", "w_food", "w_wood", "w_gold", "w_stone", "idle")}
    return {
        "id": "m", "meta": {"own": "1", "game_end": end}, "game": game,
        "board": {"1": {"age": ages(200, bronze)}, "2": {"age": ages(150, 400)}, "3": {"age": [None] * len(game)}},
        "series": dict(flat, pop=[3 + t // 20 for t in game], cap=[8 if t < 110 else 50 for t in game]),
        "people": {"fixed": [3 + t // 20 for t in game]},
        "production": {
            "spans": [span("v", 0, 60), span("v", 70, 110), span("a", 100, 199, [(100, 110)]), span("a", 230, 299), span("t", 240, 280), span("t", 310, 350)],
            "events": [{"kind": "done", "icon": "v", "t": 60, "n": 1}, {"kind": "canceled", "icon": "t", "t": 90, "n": 1}, {"kind": "done", "icon": "t", "t": 280, "n": 1}, {"kind": "done", "icon": "t", "t": 350, "n": 1}],
        },
    }


class Summary(unittest.TestCase):
    def test_times_and_values_up_to_bronze(self):
        s = opening.summary(match(), KINDS, CONF)
        # 研究の開始は、順番待ちの分を除いた時刻
        self.assertEqual(s["marks"], {"tool_start": 110, "tool": 200, "bronze_start": 230, "bronze": 300})
        self.assertEqual((s["until"], s["at"]["tool"]["villagers"]), (300, 13))
        self.assertEqual([e["t"] for e in s["done"]], [60, 280])
        self.assertEqual((s["series"]["t"][0], s["series"]["t"][-1]), (0, 300))
        self.assertTrue(all(len(v) == len(s["series"]["t"]) for v in s["series"].values()))
        self.assertLessEqual(max(x["end"] for x in s["spans"]), 300)

    def test_idle_and_capped_seconds(self):
        s = opening.summary(match(), KINDS, CONF)
        self.assertEqual(s["idle"], {"tool": 10, "bronze": 30})
        self.assertEqual(s["capped"], 10)             # 100秒で上限の8人、110秒で上限が上がる

    def test_rank_counts_only_players_whose_age_was_read(self):
        self.assertEqual(opening.summary(match(), KINDS, CONF)["rank"], {"tool": [2, 2, 1], "bronze": [1, 2, 1]})

    def test_match_without_bronze_runs_to_its_end(self):
        s = opening.summary(match(bronze=None), KINDS, CONF)
        self.assertEqual((s["marks"]["bronze"], s["marks"]["bronze_start"], s["rank"]["bronze"], s["idle"]["bronze"]), (None, None, None, None))
        self.assertEqual((s["until"], "bronze" in s["at"]), (600, False))

    def test_up_to_iron(self):
        m = match()
        m["production"]["spans"].append({"lane": 0, "icon": "a", "start": 380, "end": 449, "waiting": [], "cap_wait": 0})
        m["production"]["events"] += [{"kind": "done", "icon": "a", "t": t, "n": 1} for t in (199, 299, 449)]
        s = opening.summary(m, KINDS, CONF, "iron")
        # 鉄の時代はスコア欄に出ていないので、生産欄の時刻を使い、順位は出さない
        self.assertEqual((s["marks"]["iron_start"], s["marks"]["iron"], s["until"]), (380, 449, 449))
        self.assertEqual((s["rank"]["iron"], s["rank"]["bronze"]), (None, [1, 2, 1]))
        self.assertEqual(s["idle"], {"tool": 10, "bronze": 30, "iron": 80})
        self.assertEqual([e["t"] for e in s["done"] if e["icon"] == "t"], [280, 350])
        self.assertEqual(opening.summary(m, KINDS, CONF)["until"], 300)

    def test_gathered_adds_what_spending_hides(self):
        # 1秒ごとに10ずつ採る。5秒目に50、8秒目に200を使う(減った量は、その秒に採った10だけ小さい)
        stock = [300, 310, 320, 330, 340, 300, 310, 320, 130, 140, 150]
        self.assertEqual(opening.gathered(list(range(11)), stock, CONF), [10 * i for i in range(11)])

    def test_gathered_ignores_repairs_and_refunds(self):
        game = list(range(6))
        self.assertEqual(opening.gathered(game, [100, 99, 98, 107, 106, 105], CONF), [0, 0, 0, 9, 9, 9])
        self.assertEqual(opening.gathered(game, [50, 50, 200, 200, 200, 200], CONF), [0] * 6)

    def test_gathered_carries_over_unread_frames(self):
        self.assertEqual(opening.gathered([0, 1, 2, 3], [None, 100, None, 120], CONF), [0, 0, 0, 20])
        self.assertEqual(opening.gathered([0, 1], [None, None], CONF), [0, 0])

    def test_gathered_is_in_the_summary(self):
        m = match()
        m["series"]["wood"] = [100 + t for t in m["game"]]
        s = opening.summary(m, KINDS, CONF)
        self.assertEqual((s["at"]["tool"]["got_wood"], s["at"]["bronze"]["got_wood"], s["at"]["bronze"]["got_food"]), (200, 300, 0))
        self.assertEqual(s["series"]["got_wood"][-1], 300)

    def test_worked_sums_people_times_seconds(self):
        # 2人で3秒、5人で2秒(途中の読めないコマは5人のまま)、0人で4秒
        self.assertEqual(opening.worked([1, 4, 5, 6, 10], [2, 5, None, 0, 3]), [0, 6, 11, 16, 16])
        self.assertEqual(opening.worked([0, 2, 3], [None, 4, 4]), [0, 0, 4])

    def test_worked_is_in_the_summary(self):
        s = opening.summary(match(), KINDS, CONF)
        self.assertEqual((s["at"]["tool"]["sum_wood"], s["at"]["bronze"]["sum_wood"], s["series"]["sum_wood"][-1]), (200, 300, 300))

    def test_cut_and_merge(self):
        self.assertEqual(opening.cut([[0, 10]], [[2, 4], [3, 5], [9, 12]]), [[0, 2], [5, 9]])
        self.assertEqual(opening.merge([[5, 6], [0, 2], [1, 3], [4, 4]]), [[0, 3], [5, 6]])


if __name__ == "__main__":
    unittest.main()
