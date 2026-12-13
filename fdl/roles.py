"""Assign top/jungle/mid/bot/support to each player in each game.

The GRID feed lists a team's five players in broadcast order, which is the
standard role order in most leagues but not in all of them (for example some
LCS 2026 broadcasts). We therefore infer roles: for each team in each game we
pick the permutation of the five players that best fits

    log P(role | champion) + log P(role | player)

with both tables re-estimated over a few rounds (a small EM loop), starting
from broadcast order. Smoothing keeps rare champions and new players sane.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import permutations

ROLES = ["top", "jungle", "mid", "bot", "support"]
_PERMS = list(permutations(range(5)))


def _tables(games, key="role"):
    champ = defaultdict(Counter)
    player = defaultdict(Counter)
    for g in games:
        for t in g["teams"]:
            for p in t["players"]:
                if p.get(key) in ROLES:
                    if p.get("champ"):
                        champ[p["champ"]][p[key]] += 1
                    player[p["id"]][p[key]] += 1
    return champ, player


def _logp(counter: Counter, role: str, alpha: float) -> float:
    total = sum(counter.values())
    return math.log((counter[role] + alpha) / (total + 5 * alpha))


def assign_roles(games: list[dict], rounds: int = 3) -> dict:
    """Rewrite ``player['role']`` in place. Returns a small report of what changed."""
    for g in games:
        for t in g["teams"]:
            for p in t["players"]:
                p.setdefault("broadcast_role", p.get("role"))
    key = "broadcast_role"
    changed = 0
    for _ in range(rounds):
        champ, player = _tables(games, key)
        changed = 0
        for g in games:
            for t in g["teams"]:
                ps = [p for p in t["players"] if p.get("champ")]
                if len(ps) != 5:
                    continue
                # Round 1 trusts champions only: a player's broadcast slot can be
                # consistently "wrong", so the player table is learned afterwards.
                wp = 0.0 if key == "broadcast_role" else 1.5
                score = [[_logp(champ[p["champ"]], r, 0.5) + wp * _logp(player[p["id"]], r, 1.0)
                          for r in ROLES] for p in ps]
                best = max(_PERMS, key=lambda perm: sum(score[i][perm[i]] for i in range(5)))
                for i, p in enumerate(ps):
                    new = ROLES[best[i]]
                    if p.get("role") != new:
                        changed += 1
                    p["role"] = new
                    p["role_inferred"] = new != p.get("broadcast_role")
        key = "role"
    inferred = sum(p.get("role_inferred", False) for g in games for t in g["teams"] for p in t["players"])
    return {"players_relabelled": inferred, "last_round_changes": changed}
