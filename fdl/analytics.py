"""Draft and macro analytics over the local GRID index.

Everything here is plain Python (no third-party packages) so judges can run it
with a stock interpreter. Every number the UI shows carries its sample size.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .roles import assign_roles

ROLES = ["top", "jungle", "mid", "bot", "support"]

# Standard pro draft order (tournament draft). Each entry: (side, action).
DRAFT_ORDER: list[tuple[str, str]] = [
    ("blue", "ban"), ("red", "ban"), ("blue", "ban"), ("red", "ban"), ("blue", "ban"), ("red", "ban"),
    ("blue", "pick"), ("red", "pick"), ("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick"),
    ("red", "ban"), ("blue", "ban"), ("red", "ban"), ("blue", "ban"),
    ("red", "pick"), ("blue", "pick"), ("blue", "pick"), ("red", "pick"),
]


def phase_of(step: int) -> str:
    """0-based draft step -> human phase name."""
    if step < 6:
        return "ban1"
    if step < 12:
        return "pick1"
    if step < 16:
        return "ban2"
    return "pick2"


def pct(a: int, b: int) -> int:
    return round(100 * a / b) if b else 0


@dataclass
class Evidence:
    """A count with its denominator, so every claim shows how strongly it is supported."""
    hits: int
    total: int

    @property
    def rate(self) -> float:
        return self.hits / self.total if self.total else 0.0

    def as_dict(self) -> dict:
        return {"hits": self.hits, "total": self.total, "pct": pct(self.hits, self.total)}


def wilson_low(hits: int, total: int, z: float = 1.0) -> float:
    """Lower bound of the Wilson interval: ranks rates while punishing tiny samples."""
    if total == 0:
        return 0.0
    p = hits / total
    denom = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return (centre - margin) / denom


class Dataset:
    """Indexed games plus lookups by team, with Fearless-aware series grouping."""

    def __init__(self, index: dict):
        self.games: list[dict] = [g for g in index["games"] if g.get("valid", True) and len(g["draft"]) >= 18]
        for g in self.games:
            for t in g["teams"]:
                t["name"] = (t.get("name") or "").strip()
                for p in t["players"]:
                    p["name"] = (p.get("name") or "").strip()
        self.role_report = assign_roles(self.games)
        # Objective "firsts" come from the event timeline (team of the first event).
        for g in self.games:
            f = g.get("firsts") or {}
            for t in g["teams"]:
                t["firstKill"] = (f.get("firstBlood") or {}).get("team") == t["id"]
                t["firstDrake"] = (f.get("firstDrake") or {}).get("team") == t["id"]
                t["firstTower"] = (f.get("destroyTower") or {}).get("team") == t["id"]
                t["firstGrub"] = (f.get("slayVoidGrub") or {}).get("team") == t["id"]
        self.champ_roles: dict[str, Counter] = defaultdict(Counter)
        for g in self.games:
            for t in g["teams"]:
                for p in t["players"]:
                    if p.get("champ"):
                        self.champ_roles[p["champ"]][p["role"]] += 1
        self.series: dict[str, list[dict]] = defaultdict(list)
        for g in self.games:
            self.series[g["series"]].append(g)
        for gs in self.series.values():
            gs.sort(key=lambda g: g["number"] or 0)
        self.team_names: dict[str, str] = {}
        self.team_games: dict[str, list[dict]] = defaultdict(list)
        for g in self.games:
            for t in g["teams"]:
                self.team_names[t["id"]] = t["name"]  # latest broadcast name wins
                self.team_games[t["id"]].append(g)
        self.champions = sorted({a["champ"] for g in self.games for a in g["draft"] if a["champ"]})
        self.patches = sorted({g["patch"] for g in self.games if g.get("patch")},
                              key=lambda p: tuple(int(x) for x in p.split(".")))
        self.events = sorted({g["event"] for g in self.games if g.get("event")})

    # ------------------------------------------------------------------ lookups
    def teams(self) -> list[dict]:
        rows = []
        for tid, gs in self.team_games.items():
            last = max(g["date"] for g in gs)
            events = Counter(g["event"] for g in gs)
            rows.append({"id": tid, "name": self.team_names[tid], "games": len(gs), "last": last,
                         "event": events.most_common(1)[0][0]})
        rows.sort(key=lambda r: (r["name"].lower()))
        return rows

    def find_team(self, name: str) -> str | None:
        name = name.lower()
        for tid, n in self.team_names.items():
            if n.lower() == name:
                return tid
        return None

    def select(self, team_id: str, last_n: int | None = None, since: str | None = None,
               events: list[str] | None = None) -> list[dict]:
        gs = self.team_games.get(team_id, [])
        if since:
            gs = [g for g in gs if g["date"] >= since]
        if events:
            gs = [g for g in gs if g["event"] in events]
        gs = sorted(gs, key=lambda g: (g["date"], g["series"], g["number"] or 0))
        if last_n:
            gs = gs[-last_n:]
        return gs


def _us(g: dict, team_id: str) -> tuple[dict, dict]:
    a, b = g["teams"]
    return (a, b) if a["id"] == team_id else (b, a)


def _draft_steps(g: dict) -> list[tuple[int, dict]]:
    """Map each recorded action to its 0-based slot in the standard order."""
    out = []
    side_of = {t["id"]: t["side"] for t in g["teams"]}
    slot = 0
    for a in g["draft"]:
        # Skip forward to the next slot that matches side+action (handles missing bans).
        while slot < len(DRAFT_ORDER) and DRAFT_ORDER[slot] != (side_of.get(a["team"]), a["type"]):
            slot += 1
        if slot >= len(DRAFT_ORDER):
            break
        out.append((slot, a))
        slot += 1
    return out


# ---------------------------------------------------------------------- scouting
def scout(ds: Dataset, team_id: str, games: list[dict]) -> dict:
    """Full opponent report: draft tendencies, Fearless shifts, player pools, macro context."""
    n = len(games)
    wins = sum(_us(g, team_id)[0]["won"] for g in games)
    side_games = Counter(_us(g, team_id)[0]["side"] for g in games)
    side_wins = Counter(_us(g, team_id)[0]["side"] for g in games if _us(g, team_id)[0]["won"])

    bans_p1 = Counter()      # our bans in ban phase 1
    bans_p1_side = {"blue": Counter(), "red": Counter()}
    bans_p2 = Counter()
    bans_against = Counter()  # what opponents ban against this team
    first_picks = Counter()   # first pick of this team in the game
    first_pick_side = {"blue": Counter(), "red": Counter()}
    picks = Counter()
    pick_wins = Counter()
    by_game_no = defaultdict(Counter)
    games_by_no = Counter()
    roles_of = defaultdict(Counter)
    pools = defaultdict(lambda: defaultdict(lambda: [0, 0]))  # player -> champ -> [games, wins]
    player_role = {}
    player_games = Counter()
    for g in games:
        us, them = _us(g, team_id)
        side = us["side"]
        no = g["number"] or 1
        games_by_no[min(no, 4)] += 1
        first = True
        for slot, a in _draft_steps(g):
            mine = a["team"] == team_id
            phase = phase_of(slot)
            if a["type"] == "ban":
                if mine:
                    (bans_p1 if phase == "ban1" else bans_p2)[a["champ"]] += 1
                    if phase == "ban1":
                        bans_p1_side[side][a["champ"]] += 1
                else:
                    bans_against[a["champ"]] += 1
            elif mine and first:
                first_picks[a["champ"]] += 1
                first_pick_side[side][a["champ"]] += 1
                first = False
        for p in us["players"]:
            c = p["champ"]
            if not c:
                continue
            picks[c] += 1
            pick_wins[c] += us["won"]
            by_game_no[min(no, 4)][c] += 1
            roles_of[c][p["role"]] += 1
            pools[p["name"]][c][0] += 1
            pools[p["name"]][c][1] += us["won"]
            player_role[p["name"]] = p["role"]
            player_games[p["name"]] += 1

    def top(counter: Counter, total: int, k: int = 8, wins: Counter | None = None) -> list[dict]:
        rows = []
        for c, h in counter.most_common(k):
            row = {"champ": c, **Evidence(h, total).as_dict()}
            if wins is not None:
                row["wins"] = wins[c]
                row["losses"] = h - wins[c]
            rows.append(row)
        return rows

    # Player pools: current five (most games in the window per role).
    roster = {}
    for name, role in player_role.items():
        if role not in roster or player_games[name] > player_games[roster[role]]:
            roster[role] = name
    players = []
    for role in ROLES:
        name = roster.get(role)
        if not name:
            continue
        pool = sorted(pools[name].items(), key=lambda kv: (-kv[1][0], -kv[1][1]))
        total = player_games[name]
        top_share = pool[0][1][0] / total if pool else 0
        players.append({
            "name": name, "role": role, "games": total, "unique": len(pool),
            "concentration": round(100 * sum(v[0] for _, v in pool[:3]) / total) if total else 0,
            "pool": [{"champ": c, "games": v[0], "wins": v[1], "pct": pct(v[0], total)} for c, v in pool[:12]],
            "top_share": round(100 * top_share),
        })

    # Fearless: what they open with in game 1 vs what they fall back to in game 3+.
    fearless = {
        "game1": top(by_game_no[1], games_by_no[1], 6),
        "game2": top(by_game_no[2], games_by_no[2], 6),
        "game3plus": top(by_game_no[3] + by_game_no[4], games_by_no[3] + games_by_no[4], 6),
        "samples": {"game1": games_by_no[1], "game2": games_by_no[2],
                    "game3plus": games_by_no[3] + games_by_no[4]},
    }

    flex = [{"champ": c, "roles": dict(r), "games": sum(r.values())}
            for c, r in roles_of.items() if len(r) > 1 and sum(r.values()) >= 2]
    flex.sort(key=lambda x: -x["games"])

    report = {
        "team": {"id": team_id, "name": ds.team_names.get(team_id, team_id)},
        "sample": {"games": n, "series": len({g["series"] for g in games}), "wins": wins,
                   "from": games[0]["date"] if games else None, "to": games[-1]["date"] if games else None,
                   "events": sorted({g["event"] for g in games}),
                   "patches": sorted({g["patch"] for g in games if g.get("patch")},
                                     key=lambda p: tuple(int(x) for x in p.split(".")))},
        "sides": {s: {"games": side_games[s], "wins": side_wins[s], "pct": pct(side_wins[s], side_games[s])}
                  for s in ("blue", "red")},
        "bans_phase1": top(bans_p1, n, 15),
        "bans_phase1_by_side": {s: top(bans_p1_side[s], side_games[s], 5) for s in ("blue", "red")},
        "bans_phase2": top(bans_p2, n, 12),
        "bans_against": top(bans_against, n, 10),
        "first_picks": top(first_picks, n, 12),
        "first_picks_by_side": {s: top(first_pick_side[s], side_games[s], 5) for s in ("blue", "red")},
        "picks": top(picks, n, 40, pick_wins),
        "fearless": fearless,
        "players": players,
        "flex": flex[:8],
        "macro": macro(games, team_id),
    }
    report["insights"] = insights(report)
    return report


def macro(games: list[dict], team_id: str) -> dict:
    """Early-game context: jungle start side, first objectives, tempo."""
    n = len(games)
    fb = fd = ft = 0
    grubs = drakes = 0
    durations = []
    fb_times = []
    start = {"blue": Counter(), "red": Counter()}
    path_points = []  # early jungler positions for the heatmap (normalised 0..1)
    gank_lane = Counter()
    for g in games:
        us, them = _us(g, team_id)
        fb += us["firstKill"]
        fd += us["firstDrake"]
        ft += us["firstTower"]
        grubs += us["grubs"]
        drakes += us["drakes"]
        if g.get("duration"):
            durations.append(g["duration"])
        f = (g.get("firsts") or {}).get("firstBlood")
        if f and f.get("team") == team_id:
            fb_times.append(f["t"])
        jg = next((p for p in us["players"] if p["role"] == "jungle"), None)
        early = (jg or {}).get("early") or {}
        if "90" in early:
            x, y = early["90"]
            half = "top" if y > x else "bot"
            start[us["side"]][half] += 1
        for mark, (x, y) in early.items():
            if x is None or y is None:
                continue
            path_points.append({"t": int(mark), "x": round(x / 15000, 3), "y": round(y / 15000, 3),
                                "side": us["side"]})
        if "210" in early:
            x, y = early["210"]
            gank_lane[_zone(x, y)] += 1
    jungle_start = {}
    for s in ("blue", "red"):
        tot = sum(start[s].values())
        if tot:
            side_name, hits = start[s].most_common(1)[0]
            jungle_start[s] = {"half": side_name, "hits": hits, "total": tot, "pct": pct(hits, tot)}
    zones = sum(gank_lane.values())
    return {
        "games": n,
        "first_blood": Evidence(fb, n).as_dict(),
        "first_drake": Evidence(fd, n).as_dict(),
        "first_tower": Evidence(ft, n).as_dict(),
        "avg_grubs": round(grubs / n, 2) if n else 0,
        "avg_drakes": round(drakes / n, 2) if n else 0,
        "avg_duration_min": round(sum(durations) / len(durations) / 60, 1) if durations else None,
        "first_blood_median_s": sorted(fb_times)[len(fb_times) // 2] if fb_times else None,
        "jungle_start": jungle_start,
        "jungle_3min_zone": [{"zone": z, "hits": h, "total": zones, "pct": pct(h, zones)}
                             for z, h in gank_lane.most_common()],
        "jungle_points": path_points,
    }


def _zone(x: float, y: float) -> str:
    """Coarse map zone for a Summoner's Rift coordinate (0..~15000, blue base bottom-left)."""
    d = y - x  # >0: top-left half
    s = x + y  # small: blue side, large: red side
    if abs(d) < 2200:
        return "mid lane / river centre"
    if d > 0:
        return "top side (lane or river)" if s > 13000 or y > 11500 else "top-side jungle"
    return "bot side (lane or river)" if s > 13000 or x > 11500 else "bot-side jungle"


def insights(r: dict) -> list[dict]:
    """Plain-language, evidence-backed findings a coach can read in five seconds."""
    out = []
    n = r["sample"]["games"]
    if not n:
        return out
    name = r["team"]["name"]
    if r["bans_phase1"]:
        b = r["bans_phase1"][0]
        out.append({"kind": "ban", "text": f"{name} ban {b['champ']} in phase 1 in {b['hits']}/{b['total']} games ({b['pct']}%).",
                    "evidence": b})
    if r["first_picks"]:
        f = r["first_picks"][0]
        out.append({"kind": "pick", "text": f"Their most common first pick is {f['champ']}: {f['hits']}/{f['total']} games ({f['pct']}%).",
                    "evidence": f})
    for p in r["players"]:
        if p["games"] >= 5 and p["concentration"] >= 55 and p["pool"]:
            top3 = ", ".join(x["champ"] for x in p["pool"][:3])
            out.append({"kind": "pool", "text": f"{p['name']} ({p['role']}) played {top3} in {p['concentration']}% of {p['games']} games — a narrow pool Fearless can exhaust.",
                        "evidence": {"hits": round(p['concentration'] * p['games'] / 100), "total": p["games"], "pct": p["concentration"]}})
    js = r["macro"]["jungle_start"]
    for side, v in js.items():
        if v["total"] >= 4 and v["pct"] >= 65:
            out.append({"kind": "macro", "text": f"On {side} side their jungler is on the {v['half']} half at 1:30 in {v['hits']}/{v['total']} games ({v['pct']}%) — plan invades and lane priority around it.",
                        "evidence": v})
    m = r["macro"]
    if m["first_drake"]["total"] >= 5:
        out.append({"kind": "macro", "text": f"They take first dragon in {m['first_drake']['hits']}/{m['first_drake']['total']} games ({m['first_drake']['pct']}%) and average {m['avg_grubs']} void grubs.",
                    "evidence": m["first_drake"]})
    f3 = r["fearless"]["game3plus"]
    if r["fearless"]["samples"]["game3plus"] >= 3 and f3:
        top3 = ", ".join(x["champ"] for x in f3[:3])
        out.append({"kind": "fearless", "text": f"In game 3+ (pools shrinking) they fall back to {top3} — sample {r['fearless']['samples']['game3plus']} games.",
                    "evidence": {"hits": f3[0]["hits"], "total": f3[0]["total"], "pct": f3[0]["pct"]}})
    return out


# ------------------------------------------------------------------ recommendations
def ban_plan(report: dict, unavailable: set[str] | None = None, k: int = 5) -> list[dict]:
    """Rank target bans against this opponent.

    Score = how reliably they play it (Wilson lower bound of pick rate) x how much it
    matters (their win rate with it vs their baseline), plus a bonus when one player
    relies on it heavily. Fearless-locked champions are skipped.
    """
    unavailable = unavailable or set()
    n = report["sample"]["games"]
    if not n:
        return []
    base_wr = report["sample"]["wins"] / n
    reliance = {}
    for p in report["players"]:
        for c in p["pool"]:
            share = c["games"] / p["games"] if p["games"] else 0
            if share > reliance.get(c["champ"], (0, None))[0]:
                reliance[c["champ"]] = (share, p["name"])
    already_banned = {b["champ"]: b for b in report["bans_against"]}
    rows = []
    for row in report["picks"]:
        c = row["champ"]
        if c in unavailable:
            continue
        games_c = row["hits"]
        wr = (row["wins"] + 1) / (games_c + 2)  # Laplace-smoothed
        reliable = wilson_low(games_c, n)
        share, player = reliance.get(c, (0, None))
        score = reliable * (0.6 + max(0.0, wr - base_wr) * 2) + 0.25 * share
        why = [f"played in {games_c}/{n} games ({row['pct']}%)",
               f"{row['wins']}-{row['losses']} with it (team baseline {round(100 * base_wr)}% WR)"]
        if player and share >= 0.25:
            why.append(f"{player}'s pick in {round(100 * share)}% of their games")
        if c in already_banned:
            why.append(f"other teams already ban it vs them {already_banned[c]['hits']}x")
        rows.append({"champ": c, "score": round(score, 3), "why": why, "player": player})
    rows.sort(key=lambda r: -r["score"])
    return rows[:k]


def predict_next(report: dict, step: int, taken: set[str], first_pick: bool = False, k: int = 5) -> list[dict]:
    """Likely next action for this team at draft step `step`, from their tendencies.

    Shares are renormalised over champions still available, so a Fearless lock or
    a ban immediately moves probability to their next-most-likely options.
    """
    action = DRAFT_ORDER[step][1] if step < len(DRAFT_ORDER) else "pick"
    phase = phase_of(step) if step < len(DRAFT_ORDER) else "pick2"
    if action == "ban":
        source = report["bans_phase1"] if phase == "ban1" else report["bans_phase2"] or report["bans_phase1"]
        label = "phase-1 bans" if phase == "ban1" else "phase-2 bans"
    elif first_pick:
        source, label = report["first_picks"], "first picks"
    else:
        source, label = report["picks"], "games played"
    avail = [r for r in source if r["champ"] not in taken]
    total = sum(r["hits"] for r in avail) or 1
    return [{"champ": r["champ"], "action": action, "share": round(100 * r["hits"] / total),
             "evidence": f"{r['hits']}/{r['total']} {label}"} for r in avail[:k]]


# -------------------------------------------------------------------- win model
@dataclass
class WinModel:
    """Series-level outlook: P(blue wins) from team strength (Elo) and side.

    We also fit a version with champion win rates on top. On held-out 2026 games
    it was *less* accurate than strength + side (champion win rates do not carry
    across patches), so the live number deliberately ignores champion meta and
    the draft room shows draft evidence (comfort, priority, Fearless locks)
    instead of pretending a pick moves the odds by 3%. ``metrics`` holds both
    held-out results so the UI can show them.
    """
    bias: float = 0.0
    elo_w: float = 0.0
    elo: dict[str, float] = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)

    def prob_blue(self, blue_team: str | None, red_team: str | None) -> float:
        be = self.elo.get(blue_team, 1500.0) if blue_team else 1500.0
        re_ = self.elo.get(red_team, 1500.0) if red_team else 1500.0
        z = self.bias + self.elo_w * (be - re_) / 400
        return 1 / (1 + math.exp(-z))


def _elo_walk(games: list[dict], k: float = 24.0):
    """Return [(game, blue, red, blue_elo_before, red_elo_before)] and final ratings."""
    ratings: dict[str, float] = defaultdict(lambda: 1500.0)
    rows = []
    for g in sorted(games, key=lambda g: (g["date"], g["series"], g["number"] or 0)):
        blue = next(t for t in g["teams"] if t["side"] == "blue")
        red = next(t for t in g["teams"] if t["side"] == "red")
        rb, rr = ratings[blue["id"]], ratings[red["id"]]
        rows.append((g, blue, red, rb, rr))
        exp_b = 1 / (1 + 10 ** ((rr - rb) / 400))
        s = 1.0 if blue["won"] else 0.0
        ratings[blue["id"]] = rb + k * (s - exp_b)
        ratings[red["id"]] = rr - k * (s - exp_b)
    return rows, dict(ratings)


def _fit_logistic(rows: list[tuple[list[float], float]], epochs: int = 200, lr: float = 0.01) -> list[float]:
    w = [0.0] * (len(rows[0][0]) + 1) if rows else [0.0]
    for _ in range(epochs):
        for x, y in rows:
            xs = [1.0] + x
            z = sum(a * b for a, b in zip(w, xs))
            err = y - 1 / (1 + math.exp(-z))
            w = [a + lr * err * b for a, b in zip(w, xs)]
    return w


def _evaluate(w: list[float], rows) -> dict:
    correct, ll = 0, 0.0
    for x, y in rows:
        z = sum(a * b for a, b in zip(w, [1.0] + x))
        p = min(max(1 / (1 + math.exp(-z)), 1e-6), 1 - 1e-6)
        correct += (p >= 0.5) == (y == 1.0)
        ll -= y * math.log(p) + (1 - y) * math.log(1 - p)
    n = len(rows) or 1
    return {"accuracy": round(100 * correct / n, 1), "log_loss": round(ll / n, 3)}


def train_win_model(games: list[dict], test_from: str = "2026-01-01", prior: int = 20) -> WinModel:
    rows, final_elo = _elo_walk(games)
    split = [r for r in rows if r[0]["date"] < test_from]
    held = [r for r in rows if r[0]["date"] >= test_from]

    # Champion win rates learned on the training period only (no leakage).
    wins, n = Counter(), Counter()
    for g, b, r, _, _ in split:
        for t in (b, r):
            for p in t["players"]:
                n[p["champ"]] += 1
                wins[p["champ"]] += t["won"]

    def cwr(t):
        return sum((wins[p["champ"]] + prior / 2) / (n[p["champ"]] + prior) - 0.5 for p in t["players"])

    def xy(rs, with_champs):
        out = []
        for g, b, r, rb, rr in rs:
            x = [(rb - rr) / 400] + ([cwr(b) - cwr(r)] if with_champs else [])
            out.append((x, 1.0 if b["won"] else 0.0))
        return out

    w_strength = _fit_logistic(xy(split, False))
    w_champs = _fit_logistic(xy(split, True))
    metrics = {
        "train_games": len(split), "test_games": len(held), "test_from": test_from,
        "strength_side": _evaluate(w_strength, xy(held, False)),
        "strength_side_champion_wr": _evaluate(w_champs, xy(held, True)),
        "coin_flip_log_loss": 0.693,
    }
    w_final = _fit_logistic(xy(rows, False))
    return WinModel(bias=w_final[0], elo_w=w_final[1], elo=final_elo, metrics=metrics)


# ---------------------------------------------------------------- fearless state
def fearless_locked(series_games: list[list[str]]) -> set[str]:
    """Champions unavailable to both teams: every champion picked in an earlier game."""
    out: set[str] = set()
    for picks in series_games:
        out.update(picks)
    return out


def _open_roles(picks: list[str], champ_roles: dict[str, Counter]) -> list[str]:
    """Roles still free for a team, assigning its picks to roles greedily by certainty."""
    free = list(ROLES)
    ranked = sorted(picks, key=lambda c: -max(champ_roles.get(c, Counter({"": 1})).values()) /
                    max(1, sum(champ_roles.get(c, Counter()).values())))
    for c in ranked:
        for role, _ in champ_roles.get(c, Counter()).most_common():
            if role in free:
                free.remove(role)
                break
        else:
            if free:
                free.pop()
    return free


def recommend_for_step(ours: dict, theirs: dict, step: int, our_side: str, board: dict,
                       unavailable: set[str], champ_roles: dict[str, Counter], k: int = 5) -> list[dict]:
    """What we should do at this step, with the evidence behind each option.

    Bans: the opponent's highest-impact champions still available (``ban_plan``).
    Picks: champions our players are proven on, for roles we still need, scored by
    our comfort (games and results in the window) plus the value of denying a
    champion the opponent relies on. Fearless-locked champions never appear.
    """
    side, action = DRAFT_ORDER[step]
    if side != our_side:
        return []
    taken = (unavailable | set(board["blue_bans"]) | set(board["red_bans"])
             | set(board["blue_picks"]) | set(board["red_picks"]))
    if action == "ban":
        plan = ban_plan(theirs, taken, k)
        return [{"champ": p["champ"], "action": "ban", "why": p["why"]} for p in plan]
    our_picks = board["blue_picks"] if our_side == "blue" else board["red_picks"]
    need = _open_roles(list(our_picks), champ_roles)
    deny = {r["champ"]: r for r in theirs["picks"]}
    rows = []
    for p in ours["players"]:
        if p["role"] not in need:
            continue
        for c in p["pool"]:
            if c["champ"] in taken:
                continue
            comfort = wilson_low(c["games"], p["games"]) + 0.15 * ((c["wins"] + 1) / (c["games"] + 2))
            d = deny.get(c["champ"])
            score = comfort + (0.1 * d["pct"] / 25 if d else 0)
            why = [f"{p['name']} ({p['role']}): {c['games']} games, {c['wins']}-{c['games'] - c['wins']}"]
            if d:
                why.append(f"denies them too: they played it {d['hits']}/{d['total']}")
            flex = champ_roles.get(c["champ"], Counter())
            if sum(1 for v in flex.values() if v >= 5) > 1:
                why.append("flex: " + "/".join(r for r, v in flex.most_common() if v >= 5))
            rows.append({"champ": c["champ"], "action": "pick", "role": p["role"], "score": round(score, 3), "why": why})
    rows.sort(key=lambda r: -r["score"])
    seen, out = set(), []
    for r in rows:
        if r["champ"] not in seen:
            seen.add(r["champ"])
            out.append(r)
    return out[:k]
