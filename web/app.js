/* Fearless Draft Lab — front end (vanilla JS, no build step). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c]));
const META = { teams: [], champions: [], champ_roles: {}, draft_order: [] };
const S = { report: null, mapSide: "blue", draft: null, draftResp: null, filterRole: "", search: "" };

function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); setTimeout(() => t.classList.remove("on"), 1800); }
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function abbr(name) {
  const parts = name.replace(/[^A-Za-z ]/g, "").split(" ").filter(Boolean);
  return parts.length > 1 ? (parts[0][0] + parts[1].slice(0, 2)).toUpperCase() : name.replace(/[^A-Za-z]/g, "").slice(0, 3).toUpperCase();
}
function champ(name, extra = "") {
  const role = META.champ_roles[name] || "";
  return `<span class="champ r-${role} ${extra}" title="${esc(name)}${role ? " · " + role : ""}">${esc(abbr(name))}</span>`;
}
const ev = e => e ? `<span class="ev">${e.hits}/${e.total}${e.total ? " · " + e.pct + "%" : ""}</span>` : "";
const teamName = id => (META.teams.find(t => t.id === id) || {}).name || id;
const params = () => ({ last: $("#last").value });

/* ------------------------------------------------------------------ boot */
async function boot() {
  Object.assign(META, await api("/api/meta"));
  const opts = META.teams.map(t => `<option value="${t.id}">${esc(t.name)} · ${t.games}g</option>`).join("");
  $("#us").innerHTML = opts; $("#them").innerHTML = opts;
  $("#us").value = META.default_us || META.teams[0].id;
  const liquid = META.teams.find(t => /Liquid/.test(t.name));
  $("#them").value = (liquid || META.teams[1]).id;
  document.querySelectorAll("nav button").forEach(b => b.onclick = () => show(b.dataset.view));
  $("#them").onchange = $("#last").onchange = () => { loadScout(); if (S.draft) refreshDraft(); };
  $("#us").onchange = () => { if (S.draft) refreshDraft(); };
  $("#selfscout").onclick = () => { $("#them").value = $("#us").value; show("scout"); loadScout(); toast("Self-scout: what opponents can see about us"); };
  $("#print").onclick = () => { show("scout"); setTimeout(() => window.print(), 200); };
  const v = (location.hash || "#scout").slice(1);
  show(["scout", "draft", "model"].includes(v) ? v : "scout");
  window.addEventListener("hashchange", () => { const h = location.hash.slice(1); if (["scout", "draft", "model"].includes(h)) show(h); });
  loadScout();
  renderModel();
}
function show(v) {
  document.querySelectorAll("nav button").forEach(b => b.classList.toggle("on", b.dataset.view === v));
  document.querySelectorAll(".view").forEach(s => s.classList.toggle("on", s.id === "view-" + v));
  history.replaceState(null, "", "#" + v);
  if (v === "draft" && !S.draft) newSeries();
}

/* ----------------------------------------------------------------- scout */
async function loadScout() {
  const el = $("#view-scout");
  el.innerHTML = `<div class="empty">Loading report…</div>`;
  try {
    S.report = await api(`/api/scout?team=${encodeURIComponent($("#them").value)}&last=${params().last}`);
    renderScout();
  } catch (e) { el.innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
}

function barList(rows, cls = "", wl = false) {
  if (!rows || !rows.length) return `<div class="note">No data in this window.</div>`;
  const max = Math.max(...rows.map(r => r.pct), 1);
  return `<div class="bars">` + rows.map(r => `
    <div class="row">${champ(r.champ)}
      <div class="bar ${cls}"><i style="width:${Math.max(3, 100 * r.pct / max)}%"></i><span>${esc(r.champ)}</span></div>
      <span class="num">${r.hits}/${r.total} · ${r.pct}%${wl ? ` · ${r.wins}-${r.losses}` : ""}</span></div>`).join("") + `</div>`;
}

function renderScout() {
  const r = S.report, s = r.sample, m = r.macro;
  if (!s.games) { $("#view-scout").innerHTML = `<div class="empty">No games for this team in the window.</div>`; return; }
  const isSelf = r.team.id === $("#us").value;
  const fmtSec = v => v == null ? "–" : `${Math.floor(v / 60)}:${String(Math.round(v % 60)).padStart(2, "0")}`;
  const sides = ["blue", "red"].map(x => `<span class="chip">${x} side <b>${r.sides[x].wins}-${r.sides[x].games - r.sides[x].wins}</b></span>`).join("");
  $("#view-scout").innerHTML = `
  <div class="card hero">
    <div><div class="note">${isSelf ? "SELF-SCOUT · what opponents can learn about us" : "OPPONENT REPORT"}</div><h1>${esc(r.team.name)}</h1></div>
    <div class="chips">
      <span class="chip"><b>${s.games}</b> games · <b>${s.series}</b> series</span>
      <span class="chip">record <b>${s.wins}-${s.games - s.wins}</b></span>${sides}
      <span class="chip">${esc(s.from)} → ${esc(s.to)}</span>
      <span class="chip">patches <b>${esc(s.patches[0] || "")}–${esc(s.patches[s.patches.length - 1] || "")}</b></span>
      <span class="chip">strength (Elo) <b>${r.elo}</b></span>
    </div>
  </div>
  <div class="grid g2" style="margin-top:14px">
    <div class="card"><h3>Key findings <small class="note">every claim shows its sample</small></h3>
      <ul class="insights">${r.insights.map(i => `<li class="k-${i.kind}">${esc(i.text)}</li>`).join("") || "<li>No strong tendencies in this window.</li>"}</ul></div>
    <div class="card"><h3>${isSelf ? "What they will ban against us" : "How to beat them: ban plan"} <small class="note">reliability × impact</small></h3>
      <div class="plan">${r.ban_plan.map((p, i) => `<div class="item">${champ(p.champ)}<div><span class="rank">#${i + 1}</span><b>${esc(p.champ)}</b>
        <ul>${p.why.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div></div>`).join("")}</div></div>
  </div>
  <div class="grid g4" style="margin-top:14px">
    <div class="card"><h3>Phase-1 bans</h3>${barList(r.bans_phase1.slice(0, 8), "red")}</div>
    <div class="card"><h3>First pick</h3>${barList(r.first_picks.slice(0, 8), "green")}</div>
    <div class="card"><h3>Most played <small class="note">W-L</small></h3>${barList(r.picks.slice(0, 8), "", true)}</div>
    <div class="card"><h3>Banned against them</h3>${barList(r.bans_against.slice(0, 8), "red")}</div>
  </div>
  <div class="card" style="margin-top:14px"><h3>Fearless shift <small class="note">what they open with vs. what is left late in a series</small></h3>
    <div class="grid g3">
      <div><div class="note">Game 1 · ${r.fearless.samples.game1} games</div>${barList(r.fearless.game1)}</div>
      <div><div class="note">Game 2 · ${r.fearless.samples.game2} games</div>${barList(r.fearless.game2)}</div>
      <div><div class="note">Game 3+ · ${r.fearless.samples.game3plus} games</div>${barList(r.fearless.game3plus)}</div>
    </div></div>
  <div class="card" style="margin-top:14px"><h3>Player pools <small class="note">top-3 concentration: how much Fearless can squeeze them</small></h3>
    <div class="grid g5">${r.players.map(p => `<div class="player">
      <h4>${esc(p.name)}</h4><div class="sub">${p.role} · ${p.games} games · ${p.unique} champions</div>
      <div class="note">Top-3 share ${p.concentration}%</div><div class="meter"><i style="width:${p.concentration}%"></i></div>
      <div class="pool">${p.pool.slice(0, 6).map(c => `<div style="display:flex;gap:8px;align-items:center">${champ(c.champ)}<span style="flex:1">${esc(c.champ)}</span><span class="num">${c.games}g · ${c.wins}-${c.games - c.wins}</span></div>`).join("")}</div>
    </div>`).join("")}</div></div>
  <div class="grid g2" style="margin-top:14px">
    <div class="card"><h3>Early jungle <small class="note">jungler position at 1:30 · 2:30 · 3:30</small></h3>
      <div style="display:flex;gap:16px;flex-wrap:wrap;align-items:flex-start">
        <div><canvas class="map" id="map" width="420" height="420"></canvas>
          <div class="legend"><span style="color:#3ad29f">●</span> 1:30 &nbsp; <span style="color:#ffc04d">●</span> 2:30 &nbsp; <span style="color:#ff5a6a">●</span> 3:30 &nbsp;· blue base bottom-left · ${m.jungle_points.filter(p => p.side === S.mapSide).length} samples</div></div>
        <div style="flex:1;min-width:200px">
          <div class="seg" id="mapside"><button data-s="blue" class="${S.mapSide === "blue" ? "on" : ""}">On blue side</button><button data-s="red" class="${S.mapSide === "red" ? "on" : ""}">On red side</button></div>
          <div style="margin-top:12px">${["blue", "red"].map(x => m.jungle_start[x] ? `<div style="margin:6px 0">${x} side: on the <b>${m.jungle_start[x].half}</b> half at 1:30 ${ev(m.jungle_start[x])}</div>` : "").join("")}</div>
          <div class="note" style="margin-top:10px">Where the jungler is at 3:30</div>
          ${m.jungle_3min_zone.map(z => `<div style="margin:4px 0">${esc(z.zone)} ${ev(z)}</div>`).join("")}
        </div></div></div>
    <div class="card"><h3>Objectives &amp; tempo</h3>
      <div class="tiles">
        <div class="tile"><div class="v">${m.first_blood.pct}%</div><div class="l">First blood ${ev(m.first_blood)}</div></div>
        <div class="tile"><div class="v">${m.first_drake.pct}%</div><div class="l">First dragon ${ev(m.first_drake)}</div></div>
        <div class="tile"><div class="v">${m.first_tower.pct}%</div><div class="l">First tower ${ev(m.first_tower)}</div></div>
        <div class="tile"><div class="v">${m.avg_grubs}</div><div class="l">Void grubs / game</div></div>
        <div class="tile"><div class="v">${m.avg_drakes}</div><div class="l">Dragons / game</div></div>
        <div class="tile"><div class="v">${m.avg_duration_min ?? "–"}m</div><div class="l">Avg game length</div></div>
      </div>
      <div class="note" style="margin-top:10px">Median time of first blood when they get it: <b>${fmtSec(m.first_blood_median_s)}</b>.</div>
      <h3 style="margin-top:16px">Flex picks <small class="note">hide their roles in draft</small></h3>
      ${r.flex.length ? r.flex.map(f => `<div style="display:flex;gap:8px;align-items:center;margin:4px 0">${champ(f.champ)}<span style="flex:1">${esc(f.champ)}</span><span class="num">${Object.entries(f.roles).map(([k, v]) => k + " " + v).join(" · ")}</span></div>`).join("") : `<div class="note">No flex picks in this window.</div>`}
    </div>
  </div>`;
  document.querySelectorAll("#mapside button").forEach(b => b.onclick = () => { S.mapSide = b.dataset.s; renderScout(); });
  drawMap($("#map"), m.jungle_points.filter(p => p.side === S.mapSide));
}

function drawMap(cv, pts) {
  const c = cv.getContext("2d"), W = cv.width, H = cv.height;
  const X = x => x * W, Y = y => H - y * H;
  c.fillStyle = "#0f1f18"; c.fillRect(0, 0, W, H);
  c.lineCap = "round";
  // river (top-left to bottom-right)
  c.strokeStyle = "#16384a"; c.lineWidth = 26; c.beginPath(); c.moveTo(X(.05), Y(.95)); c.lineTo(X(.95), Y(.05)); c.stroke();
  // lanes
  c.strokeStyle = "#3a4a3f"; c.lineWidth = 14;
  c.beginPath(); c.moveTo(X(.08), Y(.12)); c.lineTo(X(.08), Y(.92)); c.lineTo(X(.88), Y(.92)); c.stroke();
  c.beginPath(); c.moveTo(X(.12), Y(.08)); c.lineTo(X(.92), Y(.08)); c.lineTo(X(.92), Y(.88)); c.stroke();
  c.beginPath(); c.moveTo(X(.12), Y(.12)); c.lineTo(X(.88), Y(.88)); c.stroke();
  // bases
  c.fillStyle = "#1d4f8a"; c.beginPath(); c.arc(X(.05), Y(.05), 34, 0, 7); c.fill();
  c.fillStyle = "#8a2333"; c.beginPath(); c.arc(X(.95), Y(.95), 34, 0, 7); c.fill();
  c.fillStyle = "#9fb0c2"; c.font = "11px Segoe UI"; c.fillText("TOP", X(.03), Y(.95)); c.fillText("BOT", X(.9), Y(.02));
  const col = { 90: "58,210,159", 150: "255,192,77", 210: "255,90,106" };
  for (const p of pts) {
    const g = c.createRadialGradient(X(p.x), Y(p.y), 0, X(p.x), Y(p.y), 16);
    g.addColorStop(0, `rgba(${col[p.t]},.55)`); g.addColorStop(1, `rgba(${col[p.t]},0)`);
    c.fillStyle = g; c.beginPath(); c.arc(X(p.x), Y(p.y), 16, 0, 7); c.fill();
  }
  for (const p of pts) { c.fillStyle = `rgb(${col[p.t]})`; c.beginPath(); c.arc(X(p.x), Y(p.y), 2.2, 0, 7); c.fill(); }
}

/* ------------------------------------------------------------ draft room */
const emptyBoard = () => ({ blue_bans: [], red_bans: [], blue_picks: [], red_picks: [], log: [] });
function newSeries(format = 3) {
  S.draft = { format, current: 0, games: [{ our_side: "blue", ...emptyBoard(), done: false }] };
  refreshDraft();
}
function curGame() { return S.draft.games[S.draft.current]; }
function stepOf(g) { return g.log.length; }

async function refreshDraft() {
  const d = S.draft, g = curGame();
  const previous = d.games.slice(0, d.current).map(x => ({ blue_picks: x.blue_picks, red_picks: x.red_picks, our_side: x.our_side }));
  try {
    S.draftResp = await api("/api/draft", {
      us: $("#us").value, them: $("#them").value, last: +params().last,
      our_side: g.our_side, previous, board: g, step: stepOf(g),
    });
  } catch (e) { toast(e.message); return; }
  renderDraft();
}

function act(name) {
  const g = curGame(), step = stepOf(g), R = S.draftResp;
  if (step >= META.draft_order.length) return toast("Draft complete — start the next game");
  if (R.locked.includes(name)) { const lb = R.locked_by[name]; return toast(`${name} is Fearless-locked (game ${lb.game}, ${lb.team})`); }
  const all = [...g.blue_bans, ...g.red_bans, ...g.blue_picks, ...g.red_picks];
  if (all.includes(name)) return toast(`${name} is already in this draft`);
  const [side, action] = META.draft_order[step];
  g[`${side}_${action}s`].push(name); g.log.push({ side, action, name });
  refreshDraft();
}
function undo() {
  const g = curGame(); const last = g.log.pop(); if (!last) return;
  const arr = g[`${last.side}_${last.action}s`]; arr.splice(arr.lastIndexOf(last.name), 1);
  refreshDraft();
}
function nextGame() {
  const d = S.draft, g = curGame();
  if (stepOf(g) < 20) { if (!confirm("This draft is not complete. Lock it anyway and go to the next game?")) return; }
  g.done = true;
  if (d.current + 1 >= d.format) return toast("Series is at its maximum length");
  if (d.current + 1 === d.games.length) d.games.push({ our_side: g.our_side === "blue" ? "red" : "blue", ...emptyBoard(), done: false });
  d.current++; refreshDraft();
}

function renderDraft() {
  const d = S.draft, g = curGame(), R = S.draftResp, step = stepOf(g);
  const us = teamName($("#us").value), them = teamName($("#them").value);
  const blueName = g.our_side === "blue" ? us : them, redName = g.our_side === "blue" ? them : us;
  const order = META.draft_order;
  const slot = (side, action, i) => {
    const arr = g[`${side}_${action}s`]; const name = arr[i];
    // index in global order of this slot
    let k = -1, cnt = 0; for (let j = 0; j < order.length; j++) if (order[j][0] === side && order[j][1] === action) { if (cnt === i) { k = j; break; } cnt++; }
    return `<div class="slot ${action} ${name ? "filled" : ""} ${k === step ? "next" : ""}" title="${action} ${i + 1}">${name ? champ(name) : (action === "ban" ? "B" : "P") + (i + 1)}</div>`;
  };
  const sideBox = (side, nm) => `<div class="side ${side}"><h4><span>${esc(nm)}${(side === g.our_side) ? " · us" : ""}</span><span class="note">${side}</span></h4>
      <div class="slots">${[0, 1, 2, 3, 4].map(i => slot(side, "ban", i)).join("")}</div>
      <div class="slots">${[0, 1, 2, 3, 4].map(i => slot(side, "pick", i)).join("")}</div></div>`;
  const turn = R.turn;
  const taken = new Set([...g.blue_bans, ...g.red_bans, ...g.blue_picks, ...g.red_picks]);
  const locked = new Set(R.locked);
  const recSet = new Set((R.recommend || []).map(r => r.champ)), prSet = new Set((R.predict || []).map(r => r.champ));
  const q = S.search.toLowerCase();
  const champs = META.champions.filter(c => (!q || c.toLowerCase().includes(q)) && (!S.filterRole || META.champ_roles[c] === S.filterRole));
  const outlook = R.outlook.ours;
  $("#view-draft").innerHTML = `
  <div class="draft-layout">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <div class="gametabs">${d.games.map((x, i) => `<button data-g="${i}" class="${i === d.current ? "on" : ""} ${x.done ? "done" : ""}">Game ${i + 1}</button>`).join("")}
          <span class="note">Bo${d.format} · Fearless: every champion picked in earlier games is locked for both teams</span></div>
        <div style="display:flex;gap:6px">
          <select id="fmt"><option value="3" ${d.format === 3 ? "selected" : ""}>Best of 3</option><option value="5" ${d.format === 5 ? "selected" : ""}>Best of 5</option></select>
          <button class="ghost" id="swap" title="Swap our side for this game">Swap sides</button>
          <button class="ghost" id="undo">Undo</button>
          <button class="ghost" id="reset">New series</button>
          <button class="primary" id="next">Lock game → next</button>
        </div>
      </div>
      <div class="board">${sideBox("blue", blueName)}${sideBox("red", redName)}</div>
      <div class="turn">${turn ? `<div>Step <b>${step + 1}/20</b> · <b class="${turn.side}">${turn.side} ${turn.action}</b> · ${turn.ours ? "<b>our turn</b>" : "their turn"} <span class="note">(${turn.phase})</span></div>` : `<div><b>Draft complete.</b> Lock this game to carry its picks into Fearless.</div>`}
        <div class="note">${locked.size} champions Fearless-locked · ${taken.size} used this game</div></div>
      <div class="pickerbar"><input id="search" placeholder="Search champion…" value="${esc(S.search)}">
        <div class="seg" id="rolef">${["", "top", "jungle", "mid", "bot", "support"].map(r => `<button data-r="${r}" class="${S.filterRole === r ? "on" : ""}">${r || "all"}</button>`).join("")}</div></div>
      <div class="champgrid">${champs.map(c => {
        const cls = locked.has(c) ? "locked" : taken.has(c) ? "taken" : recSet.has(c) ? "hl" : prSet.has(c) ? "pr" : "";
        const tip = locked.has(c) ? `Fearless-locked: game ${R.locked_by[c].game}, ${R.locked_by[c].team}` : c;
        return `<div class="cg ${cls}" data-c="${esc(c)}" title="${esc(tip)}">${champ(c)}<span>${esc(c)}</span></div>`;
      }).join("")}</div>
      <div class="note" style="margin-top:8px"><span style="color:var(--good)">green</span> = our recommendation · <span style="color:var(--red)">red</span> = their likely action · faded = used or locked</div>
    </div>
    <div class="grid" style="align-content:start">
      <div class="card"><h3>Series outlook <small class="note">team strength + side</small></h3>
        <div class="outlook"><div style="width:${outlook}%;background:#1f6fb0">${esc(us)} ${outlook}%</div><div style="width:${100 - outlook}%;background:#7a2430">${100 - outlook}%</div></div>
        <div class="note" style="margin-top:6px">Held-out accuracy ${R.outlook.model.strength_side.accuracy}% on ${R.outlook.model.test_games} games from ${R.outlook.model.test_from}. Champion win rates made it worse (${R.outlook.model.strength_side_champion_wr.accuracy}%), so picks don't move this bar — the draft evidence below does.</div>
        ${R.comfort ? `<div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap"><span class="chip">${esc(us)} comfort <b>${R.comfort.ours.games}</b> pro games on these picks${R.comfort.ours.games ? ` · <b>${R.comfort.ours.wins}-${R.comfort.ours.games - R.comfort.ours.wins}</b>` : ""}</span><span class="chip">${esc(them)} comfort <b>${R.comfort.theirs.games}</b>${R.comfort.theirs.games ? ` · <b>${R.comfort.theirs.wins}-${R.comfort.theirs.games - R.comfort.theirs.wins}</b>` : ""}</span></div>
        <div class="note" style="margin-top:4px">Comfort = games each team's own players have on the champions drafted so far (window above). Blind picks on unproven champions show up here first.</div>` : ""}</div>
      ${turn && turn.ours ? `<div class="card recs"><h3>Our ${turn.action}: recommended <small class="note">click to apply</small></h3>
        <div class="plan">${(R.recommend || []).map((r, i) => `<div class="item" data-c="${esc(r.champ)}">${champ(r.champ)}<div><span class="rank">#${i + 1}</span><b>${esc(r.champ)}</b>${r.role ? ` <span class="note">${r.role}</span>` : ""}<ul>${r.why.map(w => `<li>${esc(w)}</li>`).join("")}</ul></div></div>`).join("") || `<div class="note">No proven options left for the open roles — check the pool tracker.</div>`}</div></div>` : ""}
      ${turn && !turn.ours ? `<div class="card recs"><h3>Their likely ${turn.action} <small class="note">from their history, re-weighted to what is still available</small></h3>
        <div class="plan">${(R.predict || []).map(r => `<div class="item" data-c="${esc(r.champ)}">${champ(r.champ)}<div><b>${esc(r.champ)}</b> <span class="ev">${r.share}% of remaining</span><ul><li>${esc(r.evidence)}</li></ul></div></div>`).join("")}</div>
        <div class="note" style="margin-top:6px">Click their actual choice to record it.</div></div>` : ""}
      <div class="card pooltrack"><h3>Fearless pool tracker · ${esc(them)} <small class="note">proven = 2+ games</small></h3>
        ${R.their_pools.map(p => `<div class="p"><div class="n">${esc(p.name)}<small>${p.role} · ${p.left.length}/${p.proven} left</small></div>
          <div class="mini">${p.left.map(c => champ(c)).join("")}${p.gone.map(c => champ(c, "gone")).join("")}</div></div>`).join("")}</div>
      <div class="card pooltrack"><h3>Our pools · ${esc(us)}</h3>
        ${R.our_pools.map(p => `<div class="p"><div class="n">${esc(p.name)}<small>${p.role} · ${p.left.length}/${p.proven} left</small></div>
          <div class="mini">${p.left.map(c => champ(c)).join("")}${p.gone.map(c => champ(c, "gone")).join("")}</div></div>`).join("")}</div>
    </div>
  </div>`;
  document.querySelectorAll(".cg").forEach(e => e.onclick = () => act(e.dataset.c));
  document.querySelectorAll(".recs .item").forEach(e => e.onclick = () => act(e.dataset.c));
  document.querySelectorAll(".gametabs button").forEach(b => b.onclick = () => { S.draft.current = +b.dataset.g; refreshDraft(); });
  $("#undo").onclick = undo; $("#next").onclick = nextGame;
  $("#reset").onclick = () => newSeries(+$("#fmt").value);
  $("#fmt").onchange = e => { S.draft.format = +e.target.value; renderDraft(); };
  $("#swap").onclick = () => { const x = curGame(); if (x.log.length) return toast("Swap sides before the first action"); x.our_side = x.our_side === "blue" ? "red" : "blue"; refreshDraft(); };
  const s = $("#search"); s.oninput = () => { S.search = s.value; renderDraft(); const n = $("#search"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); };
  document.querySelectorAll("#rolef button").forEach(b => b.onclick = () => { S.filterRole = b.dataset.r; renderDraft(); });
}

/* ------------------------------------------------------------ method page */
function renderModel() {
  const m = META.model;
  $("#view-model").innerHTML = `
  <div class="grid g2">
    <div class="card"><h3>Data</h3>
      <p><b>${META.games}</b> valid games from <b>${META.series}</b> series of official GRID League of Legends data (LCK, LEC, LTA, LCS · 2025–2026), read locally from the Sky's The Limit starter repository. Nothing is uploaded anywhere.</p>
      <p class="note">Roles are inferred, not taken from broadcast order: ${META.roles.players_relabelled} player-games were relabelled (some broadcasts list players in a different order). A small EM loop fits each team's five players to roles using champion and player history.</p>
      <p class="note">Every Fearless series in the data was checked: no champion repeats inside a series, so the lock rules here match what pros play.</p></div>
    <div class="card"><h3>Win outlook: what we tested</h3>
      <table class="t"><tr><th>Model (trained before ${m.test_from})</th><th>Held-out accuracy</th><th>Log loss</th></tr>
      <tr><td>Team strength (Elo) + side</td><td><b>${m.strength_side.accuracy}%</b></td><td>${m.strength_side.log_loss}</td></tr>
      <tr><td>… + champion win rates</td><td>${m.strength_side_champion_wr.accuracy}%</td><td>${m.strength_side_champion_wr.log_loss}</td></tr>
      <tr><td>Coin flip</td><td>50%</td><td>${m.coin_flip_log_loss}</td></tr></table>
      <p class="note">Tested on ${m.test_games} games the model never saw. Champion win rates do not carry across patches, so the app does not claim a pick moves your odds by a few percent. It shows the evidence coaches act on instead: opponent priority, player comfort, and Fearless pool exhaustion.</p></div>
  </div>
  <div class="card" style="margin-top:14px"><h3>How recommendations are scored</h3>
    <ul>
      <li><b>Ban plan:</b> Wilson lower bound of the opponent's pick rate (punishes tiny samples) × their win-rate lift over their own baseline, plus a bonus when one player depends on the champion.</li>
      <li><b>Our picks:</b> champions our players are proven on for roles still open, ranked by comfort (games, results) plus the value of denying a champion the opponent plays. Fearless-locked champions never appear.</li>
      <li><b>Their likely action:</b> their own phase-1 bans, first picks and played champions, renormalised over what is still available, so each ban or lock moves probability to their next options.</li>
      <li><b>Fearless pool tracker:</b> for each player, proven champions (2+ games) left vs. gone, which shows who runs dry first in games 3–5.</li>
    </ul></div>`;
}

boot().catch(e => { document.body.insertAdjacentHTML("beforeend", `<div class="empty">Failed to start: ${esc(e.message)}</div>`); });
