import json
import unittest
from pathlib import Path

from aoe_review import production

CONF = json.loads((Path(production.__file__).with_name("config.json")).read_text(encoding="utf-8"))["production"]


def tile(icon, progress, count=1, state="normal"):
    return {"icon": icon, "progress": progress, "count": count, "state": state}


def kinds(events, kind):
    return [(e["i"], e["icon"], e["n"]) for e in events if e["kind"] == kind]


class Track(unittest.TestCase):
    def test_one_unit_is_queued_then_done(self):
        frames = [[], [tile("v", 0.1)], [tile("v", 0.5 - 0.3)], [tile("v", 0.35)], [tile("v", 0.5)],
                  [tile("v", 0.65)], [tile("v", 0.8)], [tile("v", 0.95)], []]
        ev, spans = production.track(frames, CONF)
        self.assertEqual(kinds(ev, "queued"), [(1, "v", 1)])
        self.assertEqual(kinds(ev, "done"), [(8, "v", 1)])
        self.assertEqual(kinds(ev, "canceled"), [])
        self.assertEqual((spans[0]["start"], spans[0]["end"]), (1, 8))

    def test_next_in_queue_starts_after_done(self):
        ev, spans = production.track([[tile("v", 0.95, 3)], [tile("v", 0.02, 2)]], CONF)
        self.assertEqual(kinds(ev, "queued"), [(0, "v", 3)])
        self.assertEqual(kinds(ev, "done"), [(1, "v", 1)])
        self.assertEqual(kinds(ev, "canceled"), [])
        self.assertEqual(len(spans), 1)

    def test_disappearing_early_is_not_a_completion(self):
        ev, _ = production.track([[tile("v", 0.3, 2)], []], CONF)
        self.assertEqual(kinds(ev, "done"), [])
        self.assertEqual(kinds(ev, "canceled"), [(1, "v", 2)])

    def test_two_buildings_with_same_icon_stay_separate(self):
        a = [[tile("e", 0.6), tile("e", 0.1)], [tile("e", 0.75), tile("e", 0.25)], [tile("e", 0.9), tile("e", 0.4)],
             [tile("e", 0.55)], [tile("e", 0.7)]]
        ev, spans = production.track(a, CONF)
        self.assertEqual(kinds(ev, "done"), [(3, "e", 1)])
        self.assertEqual(kinds(ev, "canceled"), [])
        self.assertEqual(len(spans), 2)

    def test_waiting_is_recorded_and_never_completes(self):
        ev, spans = production.track([[tile("v", 0, 1, "waiting")], [tile("v", 0, 1, "waiting")], []], CONF)
        self.assertEqual(spans[0]["waiting"], [0, 1])
        self.assertEqual(kinds(ev, "done"), [])

    def test_unreadable_frame_does_not_create_events(self):
        ev, spans = production.track([[tile("v", 0.3)], None, [tile("v", 0.5)]], CONF)
        self.assertEqual(kinds(ev, "queued"), [(0, "v", 1)])
        self.assertEqual(len(ev), 1)

    def test_unit_upgrade_keeps_the_same_lane(self):
        ev, spans = production.track([[tile("old", 0.4)], [tile("new", 0.45)]], CONF)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["icon"], "new")
        self.assertEqual(kinds(ev, "canceled"), [])

    def test_research_counts_once(self):
        ev, _ = production.track([[tile("t", 0.2, None)], [tile("t", 0.95, None)], []], CONF, {"t"})
        self.assertEqual(kinds(ev, "done"), [(2, "t", 1)])


class PartlyUnreadable(unittest.TestCase):
    def test_research_that_ends_while_a_neighbour_is_unreadable(self):
        """隣の枠を読めないコマでも研究の進捗は追う。追わないと、完成が取消になる。"""
        a = tile("t", 0.6)
        frames = [[tile("t", 0.55)], [a], None, None, []]
        part = {2: [tile("t", 0.8)], 3: [tile("t", 1.0)]}
        events, _ = production.track(frames, CONF, {"t"}, part)
        self.assertEqual([e["kind"] for e in events], ["queued", "done"])
        events, _ = production.track(frames, CONF, {"t"})
        self.assertEqual([e["kind"] for e in events], ["queued", "canceled"])
        self.assertEqual(a["progress"], 0.6)


class Cleanup(unittest.TestCase):
    def test_short_blank_becomes_missing(self):
        f = [[tile("v", 0.3)], [], [], [tile("v", 0.4)]]
        self.assertEqual(production.drop_blips(f, 8)[1:3], [None, None])

    def test_real_end_is_kept(self):
        f = [[tile("v", 0.9)], [], [tile("v", 0.1)]]
        self.assertEqual(production.drop_blips(f, 8)[1], [])

    def test_one_frame_extra_slot_is_a_ghost(self):
        a, g = tile("v", 0.3), tile("t", 0, None)
        self.assertEqual(production.drop_ghosts([[a], [a, g], [a]])[1], [a])
        self.assertEqual(production.drop_ghosts([[a], [a, g], [a, g]])[1], [a, g])

    def test_count_flicker_is_fixed_but_change_is_kept(self):
        f = [[tile("v", 0.1, n)] for n in (2, 7, 2, 3, 3, 3)]
        self.assertEqual([x[0]["count"] for x in production.steady_counts(f)], [2, 2, 2, 3, 3, 3])


if __name__ == "__main__":
    unittest.main()
