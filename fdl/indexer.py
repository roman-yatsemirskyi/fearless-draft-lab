"""Build a compact local index of League of Legends drafts and early-game context
from the official GRID event feeds (Sky's The Limit 2026 starter repository).

The index is written to ``.cache/lol_index.json`` inside this project. That folder
is git-ignored on purpose: it is derived from licensed data and must never be
committed or published.

Run:  python -m fdl.indexer [--data-dir PATH]
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

try:  # Python 3.14+
    from compression import zstd as _zstd

    def open_zst(path: Path):
        return _zstd.open(path, "rt", encoding="utf-8")
except ImportError:  # pragma: no cover - older Pythons
    import zstandard as _zstandard  # type: ignore

    def open_zst(path: Path):
        return _zstandard.open(path, "rt", encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
INDEX_PATH = CACHE / "lol_index.json"
ROLES = ["top", "jungle", "mid", "bot", "support"]

# Seconds after the game starts at which we sample the jungler's position.
JUNGLE_SAMPLES = (90, 150, 210)


def default_data_dir() -> Path:
    env = os.environ.get("STL_DATA_DIR")
    if env:
        return Path(env)
    return ROOT.parent / "stl-hackathon-2026-grid-starter"


def _ts(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _first_flags(team: dict) -> dict:
    """Return {objective_type: (count, completed_first)} for a team state."""
    out = {}
    for obj in team.get("objectives") or []:
        out[obj.get("type")] = (obj.get("completionCount", 0), bool(obj.get("completedFirst")))
    return out


DRAKES = ("slayOceanDrake", "slayCloudDrake", "slayMountainDrake", "slayInfernalDrake",
          "slayHextechDrake", "slayChemtechDrake")


def parse_series(path: str) -> list[dict]:
    """Stream one series file and return one record per finished, valid game."""
    final_state = None
    game_start: dict[str, float] = {}
    jungle_pos: dict[str, dict[str, dict[int, list[float]]]] = {}
    first_events: dict[str, dict[str, dict]] = {}
    session = 0
    with open_zst(Path(path)) as fh:
        for line in fh:
            env = json.loads(line)
            at = _ts(env["occurredAt"])
            for ev in env.get("events", ()):
                etype = ev.get("type")
                if etype == "grid-started-feed":
                    session += 1
                if session > 1:
                    continue  # only the first feed session holds real results
                if ev.get("includesFullState") and ev.get("seriesState"):
                    final_state = ev["seriesState"]
                if etype == "series-started-game":
                    gid = ev.get("target", {}).get("id")
                    if gid:
                        game_start[gid] = at
                    continue
                # Figure out which game is current from the delta.
                delta = ev.get("seriesStateDelta") or {}
                games = delta.get("games") or []
                gid = games[0].get("id") if games else None
                if not gid or gid not in game_start:
                    continue
                t = at - game_start[gid]
                if etype in ("player-killed-player", "player-completed-slayVoidGrub",
                             "player-completed-slayRiftHerald", "player-completed-destroyTower") or (
                        etype and etype.startswith("player-completed-slay") and etype.endswith("Drake")):
                    key = ("firstDrake" if etype.endswith("Drake") else
                           "firstBlood" if etype == "player-killed-player" else etype.split("-")[-1])
                    fe = first_events.setdefault(gid, {})
                    if key not in fe:
                        actor = ev.get("actor", {}).get("state", {})
                        fe[key] = {"t": round(t, 1), "team": actor.get("teamId"),
                                   "player": actor.get("id")}
                # Jungler early positions: sample the first event at/after each mark.
                # Positions ride on the acting player's state (abilities, items, kills...).
                if JUNGLE_SAMPLES[0] <= t <= JUNGLE_SAMPLES[-1] + 45:
                    actor = ev.get("actor") or {}
                    if actor.get("type") == "player":
                        pos = ((actor.get("state") or {}).get("game") or {}).get("position")
                        if pos:
                            slot = jungle_pos.setdefault(gid, {}).setdefault(actor.get("id"), {})
                            for mark in JUNGLE_SAMPLES:
                                if mark not in slot and mark <= t <= mark + 45:
                                    slot[mark] = [pos.get("x"), pos.get("y")]
    if not final_state:
        return []
    out = []
    series_valid = bool(final_state.get("valid", True))
    for g in final_state.get("games") or []:
        if not g.get("finished"):
            continue
        teams = g.get("teams") or []
        if len(teams) != 2:
            continue
        actions = []
        for a in sorted(g.get("draftActions") or [], key=lambda a: a.get("sequenceNumber", 0)):
            d = a.get("draftable") or {}
            actions.append({"n": a.get("sequenceNumber"), "type": a.get("type"),
                            "team": (a.get("drafter") or {}).get("id"), "champ": d.get("name")})
        trec = []
        for team in teams:
            flags = _first_flags(team)
            players = []
            for i, p in enumerate(team.get("players") or []):
                role = ROLES[i] if i < len(ROLES) else f"p{i}"  # broadcast order; fixed later by roles.assign_roles
                pos = jungle_pos.get(g["id"], {}).get(p.get("id"), {})
                players.append({"id": p.get("id"), "name": p.get("name"), "role": role,
                                "champ": (p.get("character") or {}).get("name"),
                                "kills": p.get("kills", 0), "deaths": p.get("deaths", 0),
                                "early": {str(k): v for k, v in pos.items()}})
            trec.append({
                "id": team.get("id"), "name": team.get("name"), "side": team.get("side"),
                "won": bool(team.get("won")), "kills": team.get("kills", 0),
                "firstKill": bool(team.get("firstKill")),
                "grubs": flags.get("slayVoidGrub", (0, False))[0],
                "drakes": sum(flags.get(k, (0, False))[0] for k in DRAKES),
                "firstDrake": any(flags.get(k, (0, False))[1] for k in DRAKES),
                "firstTower": flags.get("destroyTower", (0, False))[1],
                "heralds": flags.get("slayRiftHerald", (0, False))[0],
                "barons": flags.get("slayBaron", (0, False))[0],
                "players": players,
            })
        out.append({
            "series": str(final_state.get("id")), "game": g.get("id"),
            "number": g.get("sequenceNumber"), "valid": series_valid,
            "duration": (g.get("clock") or {}).get("currentSeconds"),
            "patch": (g.get("titleVersion") or {}).get("name") if isinstance(g.get("titleVersion"), dict) else g.get("titleVersion"),
            "draft": actions, "teams": trec,
            "firsts": first_events.get(g["id"], {}),
        })
    return out


def build_index(data_dir: Path, workers: int | None = None, limit: int | None = None) -> dict:
    series_rows = list(csv.DictReader(open(data_dir / "lol" / "series.csv", encoding="utf-8")))
    games_meta = {}
    for row in csv.DictReader(open(data_dir / "meta" / "games.csv", encoding="utf-8")):
        if row["title"] == "lol":
            games_meta[row["game_id"]] = row
    if limit:
        series_rows = series_rows[:limit]
    files = [str(data_dir / r["file"]) for r in series_rows]
    started = time.time()
    games: list[dict] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, recs in enumerate(pool.map(parse_series, files, chunksize=4), 1):
            games.extend(recs)
            if i % 50 == 0 or i == len(files):
                print(f"  {i}/{len(files)} series, {len(games)} games, {time.time() - started:.0f}s",
                      file=sys.stderr, flush=True)
    by_series = {r["series_id"]: r for r in series_rows}
    for g in games:
        meta = by_series.get(g["series"], {})
        gm = games_meta.get(g["game"], {})
        g["event"] = meta.get("event")
        g["stage"] = meta.get("stage")
        g["date"] = (gm.get("started_at") or meta.get("scheduled_start") or "")[:10]
        g["patch"] = gm.get("patch") or g.get("patch")
        if gm.get("session_valid") == "False":
            g["valid"] = False
    games.sort(key=lambda g: (g["date"], g["series"], g["number"] or 0))
    return {"built": datetime.now().isoformat(timespec="seconds"), "source": str(data_dir),
            "series": len(series_rows), "games": games}


def load_index(path: Path = INDEX_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", type=Path, default=default_data_dir())
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--limit", type=int, default=None, help="index only the first N series")
    args = ap.parse_args(argv)
    if not (args.data_dir / "lol" / "series.csv").exists():
        print(f"GRID data not found at {args.data_dir}. Clone "
              "https://github.com/cloud9esports/stl-hackathon-2026-grid-starter next to this "
              "project or set STL_DATA_DIR.", file=sys.stderr)
        return 2
    idx = build_index(args.data_dir, args.workers, args.limit)
    CACHE.mkdir(exist_ok=True)
    INDEX_PATH.write_text(json.dumps(idx, separators=(",", ":")), encoding="utf-8")
    print(f"Indexed {len(idx['games'])} games from {idx['series']} series -> {INDEX_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
