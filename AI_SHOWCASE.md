# AI-Powered Workflow Story: Fearless Draft Lab

How an AI coding agent and PyCharm worked together to turn 1,697 raw GRID games into a coaching tool. This is our entry for the bonus prize.

## Tools and what each did

| Tool | What it did in this project |
|---|---|
| **PyCharm** (JetBrains IDE) | Project model, interpreter, run configurations (`Server`, `Build index`, `Tests`) and the inspection profile, all committed in `.idea/`. We ran PyCharm's inspection engine over the whole project (`inspect.bat`, headless) and fixed what it found (details below). |
| **AI coding agent** (Claude, used as the coding agent) | Read the data contract in the starter repo's `AGENTS.md`, wrote the streaming indexer, the analytics, the UI and the tests, then ran experiments and reported results back. |

## The loop that worked

1. **Contract first.** The agent read `AGENTS.md` and the README of the GRID starter repo *before* writing code. That gave it four rules:
   - never commit data;
   - stream the `.zst` files;
   - partial `seriesState` is not the full state;
   - check `session_valid`.

   Each rule became a design decision: the index is written to a git-ignored `.cache/`, the indexer reads line by line, results come from the last full state, and invalid sessions are dropped.
2. **Cheap inspection before building.** It looked at the first envelopes of one series to learn the schema (`team-banned-character`, `draftActions`, the position fields on player events) instead of guessing.
3. **Verify the data, not just the code.** Three checks changed the product:
   - **Broadcast order is not role order.** A first scouting report claimed Cloud9 Kia's jungler started bottom side in 40/40 games, which looked wrong. The agent printed the five players for recent games: in some 2026 broadcasts, the "second" player was the ADC. It replaced order-based roles with a small EM role inference that uses champions in round one and player history after that. That relabelled 7,402 player-games, and the jungle stats became believable.
   - **One objective flag misled us.** The first-dragon rate came out at 98%. The `completedFirst` flag is per dragon *type*, not per game. We now derive every "first" from the event timeline.
   - **Fearless holds in the data.** We checked all 745 series: no champion repeats inside a series. That confirmed the lock rules.
4. **Let the numbers argue with the feature list.** The blueprint suggests "live draft win-rate impact". We built it and tested it on held-out games:

   | Model | Held-out accuracy (444 games of 2026) |
   |---|---|
   | Team strength (Elo) + side | **62.8%** |
   | … + champion win rates | 60.4% |

   Champion win rates made it worse, because they don't survive patches. So the bar that tracks the draft shows team strength only. Draft decisions show the evidence coaches trust instead: opponent priority, player comfort, and how much of each player's pool Fearless has already burned. The method page shows this table to the judges.
5. **IDE as the second reviewer.** PyCharm's inspections caught things the tests did not:
   - an unused import;
   - PEP 8 blank-line issues around nested functions;
   - loop variables shadowing names in the outer scope inside the draft endpoint (`c` reused three times);
   - a dict whose value types PyCharm could not reconcile.

   We fixed them and re-ran the inspections.
6. **Tests that need no licensed data.** The 13 unit tests build a synthetic index. They check the draft order, Fearless locks, role recovery from a scrambled broadcast order, ban-plan filtering, renormalised predictions, and the HTTP draft endpoint. Anyone can run them without the GRID download.

## What AI did *not* do

- **It did not invent stats.** Every number in the UI is computed from the local data, and every insight prints its `hits/total`.
- **It did not upload the data.** The licensed GRID data stays on the machine. Only code, tests and screenshots of aggregate views are in this repository, as the data licence allows.

## Time

The first working end-to-end version (index, scout, draft room, tests, demo video) took a few hours in one session. The biggest time savers were the agent reading the data contract first and the "print five real rows" habit, which exposed the role-order problem early.
