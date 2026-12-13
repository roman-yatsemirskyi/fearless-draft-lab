# Fearless Draft Lab

**Opponent scouting and a Fearless draft room for League of Legends coaches. It runs on official GRID match data on your own machine.**

Cloud9 x JetBrains: Sky's The Limit 2026. **Category 2 (LoL): Macro Scouting & Draft Management System.**

![Scout view](docs/scout.png)

## Why it exists

Fearless Draft changed draft prep. A champion picked in game 1 is gone for both teams for the rest of the series. By game 3 or game 5, the question is no longer "what does the opponent like?" It is "what do they have *left*?" Most teams still answer that from spreadsheets and memory.

Fearless Draft Lab answers it in the same way every time. Every claim shows its sample size, so a coach knows how much to trust it.

## What it does

### Scout: an opponent report in one screen

- **Key findings in plain English, each with its evidence.**
  - Example: *"Team Liquid Alienware ban Orianna in phase 1 in 14/40 games (35%)."*
  - Example: *"In game 3+ they fall back to Renekton, Rakan, Naafiri — sample 14 games."*
- **How to beat them: a ban plan.** The champions they rely on most, ranked by how reliably they play each one (Wilson lower bound, so tiny samples don't win) and by how much it matters (their win rate with it against their own baseline). One player depending on a champion adds a bonus. Every reason is listed.
- **Draft tendencies.**
  - Phase-1 bans, split by side.
  - First picks.
  - Most played champions with W-L.
  - What other teams ban against them.
- **Fearless shift.** Game 1, game 2 and game 3+ picks side by side: what they open with, and what they fall back to when pools shrink.
- **Player pools.**
  - Each player's proven champions.
  - A top-3 concentration meter that shows who Fearless can squeeze.
- **Macro context.**
  - Where their jungler is at 1:30, 2:30 and 3:30 (heatmap on a schematic map, per side).
  - Rates of first blood, first dragon and first tower.
  - Void grubs and dragons per game.
  - Game length.
  - Flex picks.
- **Self-scout.** One click runs the same report on Cloud9 Kia: what opponents can learn about us.
- **Prep sheet.** A print-ready version of the report.

### Draft Room: a Fearless series simulator

![Draft room](docs/draft.png)

- **Bo3 or Bo5, the full 20-step tournament draft order, a side swap per game.**
- **Fearless locks.** Every champion picked in earlier games is greyed out for both teams. Each lock shows which game and team it came from.
- **On our turn: recommendations with reasons.**
  - Bans: the opponent's highest-impact champions still available.
  - Picks: champions *our* players are proven on, for roles we still need, plus a bonus for denying an opponent priority.
- **On their turn: their likely action.** Taken from their own history and re-weighted over what is still available, so every ban or lock moves the probability to their next options.
- **Fearless pool tracker.** For each opponent player: how many proven champions are left vs. gone. It shows who runs dry first in games 3–5.
- **Draft comfort.** How many pro games each team's own players have on the champions drafted so far.
- **Series outlook.** Team strength (Elo) plus side, with its held-out accuracy shown next to it.

### Method & Data

![Method](docs/method.png)

The method page shows what we tested and what did not work (see below).

## Honest modelling

We trained a win model on games before 2026-01-01 and tested it on the 444 games played after that date:

| Model | Held-out accuracy | Log loss |
|---|---|---|
| Team strength (Elo) + side | **62.8%** | 0.665 |
| … + champion win rates | 60.4% | 0.680 |
| Coin flip | 50% | 0.693 |

Champion win rates made predictions *worse*, because they do not carry across patches. So the app does **not** pretend a pick moves your odds by 3%. The live outlook uses team strength and side. The draft decisions use evidence coaches already reason with: opponent priority, player comfort, Fearless pool exhaustion.

## Data handling

- **Source.** Official GRID data from the Sky's The Limit starter repository: 1,697 valid games in 745 series (LCK, LEC, LTA, LCS, 2025–2026).
- **Roles are inferred, not read from broadcast order.** Some broadcasts list players in a different order. A small EM loop fits each team's five players to roles using champion and player history: round one uses champions only, later rounds add the player's history.
- **Rule check.** We checked every series in the data: no champion repeats inside a series. The lock rules here match what pros play.
- **Objective "firsts" come from the event timeline** (the team of the first event).
- **Early jungle positions** are sampled from the jungler's own events after each mark.
- **The data never leaves your machine.**
  - The index is written to `.cache/`, which is git-ignored.
  - This repository contains no GRID data, no extracts and no derived datasets: only code, tests and screenshots of aggregate views, as the data licence allows.

## Run it

Requires Python 3.14+ (it uses the built-in `compression.zstd`). On Python 3.10–3.13, run `pip install zstandard` first. There are no other dependencies.

```bash
# 1. Get the official data next to this project (about 360 MB for LoL)
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git
cd stl-hackathon-2026-grid-starter && git sparse-checkout set meta lol && cd ..

# 2. Build the local index (about 1.5 minutes, all cores)
cd fearless-draft-lab
python -m fdl.indexer            # or: STL_DATA_DIR=/path/to/data python -m fdl.indexer

# 3. Start the app
python -m fdl.server --open      # http://127.0.0.1:8090
```

Run the tests (synthetic data, no download needed):

```bash
python -m unittest discover -s tests -t .
```

## Project layout

```
fdl/indexer.py    streams the GRID .jsonl.zst feeds -> compact local index (.cache/)
fdl/roles.py      role inference (EM over champion + player history)
fdl/analytics.py  scouting report, ban plan, next-action prediction, Fearless locks, win model
fdl/server.py     local JSON API + static web app (stdlib only)
web/              single-page UI (vanilla JS, no build step)
tests/            unit tests on a synthetic index
```

## Built with JetBrains

See [AI_SHOWCASE.md](AI_SHOWCASE.md) for what each tool did. The `.idea` folder is committed as evidence.

## Licence and credits

- **Code:** MIT (see [LICENSE](LICENSE)).
- **Match data:** © GRID eSports GmbH and Riot Games, Inc., provided by GRID through Cloud9 for this hackathon. It is not included here.
- **Trademarks.** League of Legends is a trademark of Riot Games, Inc. This project is not endorsed by Riot Games.
- **No Riot artwork.** Champions are shown as text tiles.
