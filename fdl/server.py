"""Local web app: Fearless Draft Lab.

Run:  python -m fdl.server            (then open http://127.0.0.1:8090)

Serves the static UI from ``web/`` and a small JSON API. Everything runs on the
coach's machine; the licensed GRID data never leaves it.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import analytics as A
from .indexer import INDEX_PATH, load_index

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class State:
    ds: A.Dataset
    model: A.WinModel


STATE = State()


def boot() -> None:
    if not INDEX_PATH.exists():
        print("No index yet. Run:  python -m fdl.indexer   (needs the GRID starter data)", file=sys.stderr)
        raise SystemExit(2)
    STATE.ds = A.Dataset(load_index())
    STATE.model = A.train_win_model(STATE.ds.games)


@lru_cache(maxsize=256)
def _report(team: str, last: int, since: str, events: str) -> dict:
    ds = STATE.ds
    games = ds.select(team, last_n=last or None, since=since or None,
                      events=[e for e in events.split("|") if e] or None)
    rep = A.scout(ds, team, games)
    rep["ban_plan"] = A.ban_plan(rep, set(), 5)
    rep["elo"] = round(STATE.model.elo.get(team, 1500))
    return rep


def meta() -> dict:
    ds = STATE.ds
    roles = {c: r.most_common(1)[0][0] for c, r in ds.champ_roles.items() if r}
    return {
        "teams": ds.teams(),
        "champions": ds.champions,
        "champ_roles": roles,
        "champ_role_counts": {c: dict(r) for c, r in ds.champ_roles.items()},
        "events": ds.events,
        "patches": ds.patches,
        "draft_order": A.DRAFT_ORDER,
        "model": STATE.model.metrics,
        "roles": ds.role_report,
        "games": len(ds.games),
        "series": len(ds.series),
        "default_us": ds.find_team("Cloud9 Kia"),
        "elo": {k: round(v) for k, v in STATE.model.elo.items()},
    }


def draft(body: dict) -> dict:
    """Evaluate a Fearless series state.

    body = {us, them, last, since, events, our_side, previous: [{blue_picks, red_picks}],
            board: {blue_bans, red_bans, blue_picks, red_picks}, step}
    """
    ds = STATE.ds
    window = (int(body.get("last") or 0), body.get("since") or "", "|".join(body.get("events") or []))
    ours = _report(body["us"], *window)
    theirs = _report(body["them"], *window)
    our_side = body.get("our_side", "blue")
    their_side = "red" if our_side == "blue" else "blue"
    prev = body.get("previous") or []
    locked = A.fearless_locked([list(g.get("blue_picks", [])) + list(g.get("red_picks", [])) for g in prev])
    locked_by = {}
    for i, g in enumerate(prev, 1):
        for side in ("blue", "red"):
            who = body["us"] if side == g.get("our_side", our_side) else body["them"]
            for champ_name in g.get(f"{side}_picks", []):
                locked_by[champ_name] = {"game": i, "team": ds.team_names.get(who, who)}
    board = {k: list(body.get("board", {}).get(k, [])) for k in ("blue_bans", "red_bans", "blue_picks", "red_picks")}
    step = int(body.get("step", 0))
    taken = locked | set().union(*board.values())
    out: dict = {"locked": sorted(locked), "locked_by": locked_by, "step": step}
    if step < len(A.DRAFT_ORDER):
        side, action = A.DRAFT_ORDER[step]
        out["turn"] = {"side": side, "action": action, "ours": side == our_side, "phase": A.phase_of(step)}
        if side == our_side:
            out["recommend"] = A.recommend_for_step(ours, theirs, step, our_side, board, locked, ds.champ_roles)
        else:
            their_picks = board[f"{their_side}_picks"]
            out["predict"] = A.predict_next(theirs, step, taken, first_pick=(action == "pick" and not their_picks))

    # Fearless pool tracker: how much of each opponent player's proven pool is left.
    def pools(rep):
        rows = []
        for p in rep["players"]:
            proven = [x for x in p["pool"] if x["games"] >= 2]
            left = [x["champ"] for x in proven if x["champ"] not in taken]
            gone = [x["champ"] for x in proven if x["champ"] in taken]
            rows.append({"name": p["name"], "role": p["role"], "proven": len(proven),
                         "left": left, "gone": gone})
        return rows
    out["their_pools"] = pools(theirs)
    out["our_pools"] = pools(ours)

    def comfort(rep, picks):
        games = wins = 0
        for name in picks:
            best = max((x for p in rep["players"] for x in p["pool"] if x["champ"] == name),
                       key=lambda x: x["games"], default=None)
            if best:
                games += best["games"]
                wins += best["wins"]
        return {"games": games, "wins": wins}
    out["comfort"] = {"ours": comfort(ours, board[f"{our_side}_picks"]),
                      "theirs": comfort(theirs, board[f"{their_side}_picks"])}
    blue_team = body["us"] if our_side == "blue" else body["them"]
    red_team = body["them"] if our_side == "blue" else body["us"]
    pb = STATE.model.prob_blue(blue_team, red_team)
    out["outlook"] = {"ours": round(100 * (pb if our_side == "blue" else 1 - pb)),
                      "model": STATE.model.metrics}
    return out


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, fmt, *args):  # quieter console
        if "/api/" in (args[0] if args else ""):
            return
        super().log_message(fmt, *args)

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/api/meta":
                return self._json(meta())
            if u.path == "/api/scout":
                team = q.get("team") or ""
                if team not in STATE.ds.team_names:
                    return self._json({"error": "unknown team"}, 404)
                return self._json(_report(team, int(q.get("last") or 0), q.get("since", ""), q.get("events", "")))
        except Exception as exc:  # pragma: no cover - surfaced to the UI
            return self._json({"error": str(exc)}, 500)
        return super().do_GET()

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/draft":
            return self._json({"error": "not found"}, 404)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            return self._json(draft(body))
        except KeyError as exc:
            return self._json({"error": f"missing field {exc}"}, 400)
        except Exception as exc:  # pragma: no cover
            return self._json({"error": str(exc)}, 500)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Fearless Draft Lab local server")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", action="store_true", help="open the browser")
    args = ap.parse_args(argv)
    boot()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}"
    print(f"Fearless Draft Lab: {url}  ({len(STATE.ds.games)} games indexed)")
    if args.open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
