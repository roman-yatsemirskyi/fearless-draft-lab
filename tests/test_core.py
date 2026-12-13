"""Unit tests on a small synthetic index, so they run without the licensed GRID data.

Run:  python -m unittest discover -s tests
"""
import random
import unittest

from fdl import analytics as A
from fdl import roles as R
from fdl import server as S

POOLS = {
    "top": ["Rumble", "Gnar", "Jax", "Renekton"],
    "jungle": ["Vi", "Sejuani", "Xin Zhao", "Wukong"],
    "mid": ["Azir", "Ahri", "Orianna", "Taliyah"],
    "bot": ["Ezreal", "Varus", "Jhin", "Kai'Sa"],
    "support": ["Rell", "Rakan", "Alistar", "Nautilus"],
}
BAN_POOL = ["Ashe", "Lulu", "Corki", "Skarner", "Kalista", "Yone", "Poppy", "Jayce", "Ryze", "Leona", "Neeko"]


def make_game(series, number, date, a, b, a_blue, a_wins, rng, used):
    blue, red = (a, b) if a_blue else (b, a)

    def team(tid, side):
        players = []
        for i, role in enumerate(A.ROLES):
            options = [c for c in POOLS[role] if c not in used] or POOLS[role]
            champ = options[0] if tid == "T1" else rng.choice(options)
            used.add(champ)
            players.append({"id": f"{tid}-{role}", "name": f"{tid}_{role}", "role": role, "champ": champ,
                            "kills": 0, "deaths": 0, "early": {"90": [3000, 9000] if side == "blue" else [9000, 12500]}})
        won = (tid == a) == a_wins
        return {"id": tid, "name": "Team " + tid, "side": side, "won": won, "kills": 5, "firstKill": won,
                "grubs": 3 if won else 0, "drakes": 2, "firstDrake": won, "firstTower": won,
                "heralds": 0, "barons": 0, "players": players}

    tb, tr = team(blue, "blue"), team(red, "red")
    bans = rng.sample([c for c in BAN_POOL if c != "Ashe"], 10)
    if "T1" in (blue, red):
        bans[0 if blue == "T1" else 1] = "Ashe"  # T1 always bans Ashe first
    draft, bi = [], 0
    picks = {"blue": [p["champ"] for p in tb["players"]], "red": [p["champ"] for p in tr["players"]]}
    pi = {"blue": 0, "red": 0}
    for n, (side, action) in enumerate(A.DRAFT_ORDER, 1):
        tid = blue if side == "blue" else red
        if action == "ban":
            champ = bans[bi]
            bi += 1
        else:
            champ = picks[side][pi[side]]
            pi[side] += 1
        draft.append({"n": n, "type": action, "team": tid, "champ": champ})
    return {"series": series, "game": f"{series}-{number}", "number": number, "valid": True, "duration": 1800,
            "patch": "16.1", "draft": draft, "teams": [tb, tr], "event": "Test League", "stage": "S",
            "date": date, "firsts": {"firstBlood": {"t": 300, "team": a if a_wins else b},
                                     "firstDrake": {"t": 400, "team": a if a_wins else b}}}


def make_index(seed=7):
    rng = random.Random(seed)
    games = []
    teams = ["T1", "T2", "T3", "T4"]
    s = 0
    for month in range(1, 10):
        for a in teams:
            for b in teams:
                if a >= b:
                    continue
                s += 1
                used = set()
                for number in (1, 2):
                    a_wins = rng.random() < (0.8 if a == "T1" else 0.5)
                    games.append(make_game(str(s), number, f"2025-{month:02d}-{10 + number:02d}", a, b,
                                           number == 1, a_wins, rng, used))
    for month in range(1, 4):  # a 2026 test period
        for a, b in (("T1", "T2"), ("T3", "T4")):
            s += 1
            used = set()
            games.append(make_game(str(s), 1, f"2026-{month:02d}-05", a, b, True, a == "T1", rng, used))
    return {"games": games}


class DraftOrderTests(unittest.TestCase):
    def test_order_has_ten_bans_and_ten_picks(self):
        self.assertEqual(len(A.DRAFT_ORDER), 20)
        self.assertEqual(sum(a == "ban" for _, a in A.DRAFT_ORDER), 10)
        for side in ("blue", "red"):
            self.assertEqual(sum(s == side and a == "pick" for s, a in A.DRAFT_ORDER), 5)

    def test_phases(self):
        self.assertEqual([A.phase_of(i) for i in (0, 5, 6, 11, 12, 15, 16, 19)],
                         ["ban1", "ban1", "pick1", "pick1", "ban2", "ban2", "pick2", "pick2"])


class StatsTests(unittest.TestCase):
    def test_wilson_punishes_small_samples(self):
        self.assertLess(A.wilson_low(1, 1), A.wilson_low(30, 40))
        self.assertEqual(A.wilson_low(0, 0), 0.0)

    def test_fearless_lock_is_union_of_previous_picks(self):
        self.assertEqual(A.fearless_locked([["Vi", "Azir"], ["Rell"]]), {"Vi", "Azir", "Rell"})


class RoleTests(unittest.TestCase):
    def test_roles_recovered_from_shuffled_broadcast_order(self):
        idx = make_index()
        # Scramble broadcast order for one team in one game; champions stay informative.
        g = idx["games"][5]
        team = g["teams"][0]
        team["players"] = list(reversed(team["players"]))
        truth = {p["id"]: p["role"] for p in team["players"]}
        for i, p in enumerate(team["players"]):
            p["role"] = A.ROLES[i]
        R.assign_roles(idx["games"])
        self.assertEqual({p["id"]: p["role"] for p in team["players"]}, truth)


class ScoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = A.Dataset(make_index())
        cls.rep = A.scout(cls.ds, "T1", cls.ds.select("T1"))

    def test_sample_and_evidence(self):
        s = self.rep["sample"]
        self.assertEqual(s["games"], len(self.ds.select("T1")))
        top_ban = self.rep["bans_phase1"][0]
        self.assertEqual(top_ban["champ"], "Ashe")
        self.assertEqual(top_ban["hits"], top_ban["total"])  # every game

    def test_insight_mentions_sample(self):
        texts = " ".join(i["text"] for i in self.rep["insights"])
        self.assertIn("Ashe", texts)
        self.assertRegex(texts, r"\d+/\d+ games")

    def test_ban_plan_skips_unavailable(self):
        plan = A.ban_plan(self.rep, set(), 3)
        self.assertTrue(plan)
        first = plan[0]["champ"]
        plan2 = A.ban_plan(self.rep, {first}, 3)
        self.assertNotIn(first, [p["champ"] for p in plan2])

    def test_predict_renormalises(self):
        p = A.predict_next(self.rep, 0, set())
        self.assertEqual(p[0]["champ"], "Ashe")
        p2 = A.predict_next(self.rep, 0, {"Ashe"})
        self.assertNotIn("Ashe", [x["champ"] for x in p2])
        self.assertLessEqual(abs(sum(x["share"] for x in p2) - 100), 100)

    def test_macro_first_drake_from_timeline(self):
        m = self.rep["macro"]
        self.assertEqual(m["first_drake"]["hits"], self.rep["sample"]["wins"])

    def test_pick_recommendations_respect_open_roles(self):
        theirs = A.scout(self.ds, "T2", self.ds.select("T2"))
        board = {"blue_bans": [], "red_bans": [], "blue_picks": ["Rumble"], "red_picks": []}
        recs = A.recommend_for_step(self.rep, theirs, 9, "blue", board, set(), self.ds.champ_roles)
        self.assertTrue(recs)
        self.assertNotIn("top", [r["role"] for r in recs])
        self.assertNotIn("Rumble", [r["champ"] for r in recs])


class ModelTests(unittest.TestCase):
    def test_strength_model_learns_the_strong_team(self):
        ds = A.Dataset(make_index())
        m = A.train_win_model(ds.games, test_from="2026-01-01")
        self.assertGreater(m.elo["T1"], m.elo["T2"])
        self.assertGreater(m.prob_blue("T1", "T2"), 0.5)
        self.assertIn("strength_side", m.metrics)


class ServerTests(unittest.TestCase):
    def test_draft_endpoint_locks_previous_picks(self):
        S.STATE.ds = A.Dataset(make_index())
        S.STATE.model = A.train_win_model(S.STATE.ds.games)
        S._report.cache_clear()
        body = {"us": "T1", "them": "T2", "last": 0, "our_side": "blue",
                "previous": [{"blue_picks": ["Rumble", "Vi"], "red_picks": ["Gnar"], "our_side": "red"}],
                "board": {"blue_bans": [], "red_bans": [], "blue_picks": [], "red_picks": []}, "step": 0}
        out = S.draft(body)
        self.assertEqual(set(out["locked"]), {"Rumble", "Vi", "Gnar"})
        self.assertEqual(out["locked_by"]["Gnar"]["team"], "Team T1")
        self.assertTrue(out["turn"]["ours"])
        for r in out["recommend"]:
            self.assertNotIn(r["champ"], out["locked"])
        self.assertIn("comfort", out)
        self.assertTrue(0 <= out["outlook"]["ours"] <= 100)


if __name__ == "__main__":
    unittest.main()
