// Draws the live pages and keeps them current. One request to the server stays
// open and is answered the moment something changes, so bids appear at once.
"use strict";

const root = document.getElementById("live");
const toastBox = document.getElementById("toast");
const page = root.dataset.page; // auction, bid, screen or follow
const myTeam = Number(root.dataset.team) || null;

let state = null;
let deadline = 0; // on this device's own clock
let online = true;
let busy = false;
let wasUp = false; // the countdown had reached zero when the page was last drawn
let priceMoved = 0; // when another team last changed the price
let calmUntil = 0; // the auctioneer's buttons ignore presses until then
let rewound = false; // the last answer looked older than the page
let nextFrom = 0; // Next player ignores presses until then
let held = false; // a button is being pressed right now
let owed = false; // a redraw is waiting for that press to end
const shown = {}; // what was drawn last, to animate only real changes

// --- Building the page. Text is always added as text, never as HTML. ---

const SVG = "http://www.w3.org/2000/svg";
function h(tag, attrs, ...children) {
  const [name, ...classes] = tag.split(".");
  const svg = ["svg", "path", "text"].includes(name);
  const el = svg ? document.createElementNS(SVG, name) : document.createElement(name);
  if (classes.length) el.setAttribute("class", classes.join(" "));
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "onclick") el.addEventListener("click", value);
    else if (key === "colour") el.style.setProperty("--c", value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
  return el;
}
const num = (n) => Number(n).toLocaleString("en-IN");
const people = (n) => `${n} player${n === 1 ? "" : "s"}`;
const team = (id) => state.teams.find((t) => t.id === id) || null;

function logo(t, cls = "") {
  if (t.logo) return h("img.logo" + cls, { src: "/uploads/" + encodeURIComponent(t.logo), alt: "" });
  const initials = t.name.split(/\s+/).map((w) => [...w][0]).slice(0, 2).join("").toUpperCase();
  return h("svg.logo" + cls, { viewBox: "0 0 60 70", "aria-hidden": "true" },
    h("path", { fill: t.colour, stroke: "#fff", "stroke-width": 3, "stroke-linejoin": "round", d: "M30 3 56 11V36C56 52 44 62 30 67 16 62 4 52 4 36V11Z" }),
    h("path", { fill: "#fff", "fill-opacity": ".22", d: "M30 3 56 11V20H4V11Z" }),
    h("text", { x: 30, y: 47, "text-anchor": "middle", fill: "#fff", "font-weight": 800, "font-size": 23 }, initials));
}

function face(p, colour = "#5d606b") {
  if (p.photo) return h("img.face", { src: "/uploads/" + encodeURIComponent(p.photo), alt: "" });
  return h("svg.face.shirt", { viewBox: "0 0 100 104", "aria-hidden": "true" },
    h("path", { fill: colour, stroke: "#fff", "stroke-width": 2.5, "stroke-linejoin": "round", d: "M34 5C40 13 60 13 66 5L80 11 97 32 82 46 77 41V99H23V41L18 46 3 32 20 11Z" }),
    h("text", { x: 50, y: 69, "text-anchor": "middle", fill: "#fff", "font-weight": 800, "font-size": 34 }, p.jersey === null ? "" : String(p.jersey)));
}

const stats = (p) => p.stats.length > 0 && h("dl.stats", null, p.stats.map(([label, value]) => h("div", null, h("dt", null, label), h("dd", null, num(value)))));
const about = (p) => p.position + (p.college ? ", " + p.college : "");

// --- Time ---

const left = () => (state.state === "running" ? Math.max(0, deadline - performance.now()) : state.remaining_ms);
const timeUp = () => state.state === "running" && left() <= 0;

function clock() {
  if (!["ready", "running", "paused"].includes(state.state)) return null;
  return h("div.clock", { "data-clock": true, role: "timer" }, h("b"), h("i", null, h("u")));
}

function tick() {
  if (!state) return;
  const ms = left();
  document.querySelectorAll("[data-clock]").forEach((el) => {
    const seconds = String(Math.ceil(ms / 1000));
    const label = el.querySelector("b");
    if (label.textContent !== seconds) label.textContent = seconds;
    el.querySelector("u").style.transform = `scaleX(${Math.min(1, ms / state.total_ms)})`;
    el.classList.toggle("low", state.state === "running" && ms <= 5000);
  });
  if (timeUp() !== wasUp) draw();
}

// --- Talking to the server ---

function apply(next) {
  // An answer that arrived late is dropped. Two in a row mean the server's data was replaced.
  if (state && next.version < state.version && !rewound) {
    rewound = true;
    return;
  }
  rewound = false;
  const before = state;
  state = next;
  deadline = performance.now() + next.remaining_ms;
  if (before && before.next_bid !== next.next_bid && next.leader_id !== myTeam) priceMoved = performance.now();
  const outbid = before && before.leader_id === myTeam && next.leader_id && next.leader_id !== myTeam;
  if (page === "bid" && outbid && navigator.vibrate) navigator.vibrate(200);
  draw();
}

function setOnline(value) {
  if (online === value) return;
  online = value;
  draw();
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
let waiting = null; // the open request
let fresh = false; // ask for everything next time, because the clock may have slept

async function listen() {
  for (;;) {
    if (document.hidden) {
      await new Promise((done) => document.addEventListener("visibilitychange", done, { once: true }));
      continue;
    }
    waiting = new AbortController();
    const limit = setTimeout(() => waiting.abort("slow"), 8000);
    const asked = fresh || !state || !online ? "" : `?v=${state.version}` + (page === "follow" ? "" : "&wait=1");
    fresh = false;
    const asking = performance.now();
    try {
      const reply = await fetch("/api/state" + asked, { signal: waiting.signal });
      if (reply.status === 200) apply(await reply.json());
      else if (reply.status !== 204) throw new Error(reply.status);
      setOnline(true);
      if (page === "follow") await sleep(2000);
      // The server had no room to hold this request, so ask again in a moment.
      else if (reply.status === 204 && performance.now() - asking < 1000) await sleep(1000);
    } catch {
      if (!fresh) {
        setOnline(false);
        await sleep(800);
      }
    } finally {
      clearTimeout(limit);
    }
  }
}
document.addEventListener("visibilitychange", () => {
  fresh = true;
  if (waiting) waiting.abort("page shown or hidden");
  if (!document.hidden) stayAwake();
});
addEventListener("offline", () => setOnline(false));

async function send(path, body) {
  if (busy) return;
  busy = true;
  draw();
  try {
    const reply = await fetch("/api/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout ? AbortSignal.timeout(3000) : undefined,
    });
    if (reply.status === 401) return location.assign("/login");
    const answer = await reply.json();
    busy = false;
    if (answer.state) apply(answer.state);
    if (!answer.ok) toast(answer.message);
  } catch {
    toast("That didn't go through. Try again.");
    setOnline(false);
    fresh = true; // reconnect now instead of when the open request ends
    if (waiting) waiting.abort("reconnect");
  } finally {
    busy = false;
    draw();
  }
}

let toastTimer;
function toast(message) {
  toastBox.textContent = message;
  toastBox.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toastBox.hidden = true), 4000);
}

// Keep phones and the projector from going to sleep, where the browser allows it.
async function stayAwake() {
  try {
    await navigator.wakeLock.request("screen");
  } catch { /* only available on secure addresses */ }
}

// --- Pages ---

const manage = (action, extra) => send("manager/" + action, { player_id: state.player ? state.player.id : null, ...extra });

function price(cls = "") {
  const value = state.price ?? state.player.base_price;
  const key = `${state.player.id}:${value}:${state.leader_id}`;
  const changed = shown.price !== undefined && shown.price !== key;
  shown.price = key;
  return h("strong.big" + cls + (changed ? ".pop" : ""), null, num(value));
}

// One button often replaces another in the same place. A double click must not press both.
const calm = () => (calmUntil = performance.now() + 700);
async function press(action, extra) {
  if (performance.now() < (action === "next" ? Math.max(calmUntil, nextFrom) : calmUntil)) return;
  calm();
  await manage(action, extra);
  calm();
}

function button(label, key, cls, action, disabled) {
  return h("button.btn" + cls, { type: "button", onclick: () => press(...[action].flat()), disabled: disabled || busy || !online }, label, key && h("kbd", null, key));
}

const finished = () => !state.counts.waiting && !state.counts.unsold && state.counts.sold > 0;

// One button per group of positions that still has players waiting.
const positionButtons = (except) => h("div.positions", null, state.positions.filter((x) => x.name !== except).map((x) =>
  h("button.card", { type: "button", disabled: busy || !online, onclick: () => press("next", { position: x.name }) },
    h("strong.big", null, x.code), h("span", null, h("b", null, x.name), h("span", null, `${x.waiting} waiting`)))));

function auctionPage() {
  const s = state, p = s.player, leader = team(s.leader_id);
  let main;
  if (!p) {
    const next = s.counts.waiting > 0;
    main = h("div", null,
      h("h2", null, next ? (s.round > 1 ? `Round ${s.round}: choose a position` : "Choose a position") : finished() ? "The auction is over" : s.counts.unsold ? `Round ${s.round} is over` : "No players yet"),
      h("p.lead-text", null, next ? `${people(s.counts.waiting)} waiting. Players from the position you choose come up in random order. The timer stays off until you press Start.`
        : s.counts.unsold ? `${people(s.counts.unsold)} unsold. You can bring them back for another round.`
        : finished() ? "Every player has a team." : "Add players first."),
      next && positionButtons(),
      h("div.row", null,
        !next && s.counts.unsold > 0 && button(`Start round ${s.round + 1}`, "", "", "round"),
        !next && h("a.btn.line", { href: "/squads" }, "See squads")));
  } else {
    const over = s.state === "sold" || s.state === "unsold";
    const up = timeUp();
    let first, situation;
    if (over) {
      situation = s.state === "sold" ? `Sold to ${leader.name} for ${num(s.price)}` : "Unsold";
      const more = s.positions.find((x) => x.name === s.position);
      first = button(more ? `Next ${more.code}` : s.counts.waiting ? "Choose next position" : "Finish round", "N", "", "next");
    } else if (up) {
      situation = leader ? `Time's up. ${leader.name} win at ${num(s.price)}` : "Time's up. Nobody bid";
      first = leader ? button("Sold", "S", ".good", "sold") : button("Unsold", "U", "", "unsold");
    } else if (s.state === "ready") {
      situation = "Bidding is closed until you start";
      first = button("Start", "Space", ".good", "start");
    } else {
      situation = leader ? `${leader.name} lead. Next bid is ${num(s.next_bid)}` : `Waiting for a first bid of ${num(s.next_bid)}`;
      if (s.state === "paused") situation = "Paused. " + situation;
      first = s.state === "paused" ? button("Resume", "Space", ".good", "resume") : button("Pause", "Space", "", "pause");
    }
    if (shown.first !== undefined && shown.first !== first.textContent) {
      calm();
      if (over) nextFrom = performance.now() + 1500; // the next player makes this result final
    }
    shown.first = first.textContent;
    main = h("div", null,
      h("section.lot", null, face(p, leader ? leader.colour : undefined),
        h("div", null, h("h2", null, p.name), h("p.muted", null, about(p)), stats(p)),
        h("div.now", null, h("span.muted", null, s.price === null ? "Base price" : s.state === "sold" ? "Sold for" : "Current bid"), price(),
          h("span.lead", { colour: leader && leader.colour }, leader ? leader.name : "No bids yet"))),
      h("div.situation", { "aria-live": "polite" }, h("h2", null, situation), clock()),
      h("div.hammer", null, first,
        over ? button("Undo result", "", ".line", "undo-sale") : button("Restart timer", "R", ".line", "restart", s.state === "ready"),
        over ? null : button("Undo bid", "Z", ".line", ["undo", { amount: s.price }], !leader)),
      over && s.positions.some((x) => x.name !== s.position) && s.positions.some((x) => x.name === s.position)
        ? [h("p.help", null, `Or leave the other ${s.position.toLowerCase()}s for later and switch to:`), positionButtons(s.position)] : null,
      over ? null : h("p.help", null, "Captains bid on their phones. If a phone stops working, click the team here to bid for them."),
      over ? null : h("div.cards", null, s.teams.map((t) => {
        const leads = t.id === s.leader_id, out = !leads && (t.full || t.max_bid < s.next_bid);
        const note = leads ? "Leading" : t.full ? "Squad is full" : out ? `Can only go to ${num(t.max_bid)}` : s.passes.includes(t.id) ? "Said no" : `${num(t.purse)} left`;
        return h("button.card" + (leads ? ".leading" : "") + (out ? ".out" : ""), {
          type: "button", colour: t.colour, disabled: leads || out || up || s.state !== "running" || busy || !online,
          onclick: () => manage("bid", { team_id: t.id, amount: s.next_bid }),
        }, logo(t), h("span", null, h("b", null, t.name), h("span", null, note)));
      })));
  }
  return h("div.control", null, main, h("aside.side", null,
    h("p.row", null, h("a.btn.line", { href: "/screen", target: "_blank" }, "Open big screen")),
    h("h2", { style: "margin-top:1.5rem" }, "Still to come"),
    h("ul.list", null, s.positions.length ? s.positions.map((x) => h("li", null, h("span.grow", null, x.name === s.position ? h("b", null, x.name) : x.name), h("b", null, num(x.waiting)))) : h("li.muted", null, "Nobody else in this round.")),
    h("h2", null, `Sold (${s.counts.sold} of ${s.counts.total})`),
    h("ul.list", null, s.just_sold.length ? s.just_sold.map((x) => h("li", null, logo(team(x.team_id), ".small"), h("span.grow", null, h("b", null, x.name), h("span", null, team(x.team_id).name)), h("b", null, num(x.price)))) : h("li.muted", null, "Nobody yet."))));
}

// A tap that lands just as another team bids was meant for the old price.
function bid(playerId, amount) {
  if (performance.now() - priceMoved < 250) return toast("Another team just bid. Check the new price.");
  send("bid", { player_id: playerId, amount });
}

// The price panel shared by captains and spectators.
function holds() {
  const s = state, leader = team(s.leader_id), mine = leader && leader.id === myTeam;
  const text = s.state === "sold" ? `Sold to ${leader.name}` : s.state === "unsold" ? "Unsold"
    : leader ? (mine ? "Your bid" : `${leader.name} have the bid`) : "Base price";
  return h("div.holds", { colour: leader && leader.colour },
    h("div", null, leader && logo(leader), h("div", null, h("p", null, text), price())), clock());
}
const nowUp = (p) => h("div.who-now", null, face(p), h("div", null, h("h2", null, p.name), h("p", null, about(p)),
  p.stats.length > 0 && h("p.muted", null, p.stats.map(([label, value]) => `${label} ${num(value)}`).join(", ")), state.price !== null && h("p.muted", null, `Base price ${num(p.base_price)}`)));
const between = () => h("p.empty", null, finished() ? "The auction is over." : "Waiting for the auctioneer to show a player.");

// Six on the pitch: which places this team still has to fill, and who is left to buy.
function lineup(me) {
  return h("section.lineup", null, h("h3", null, "Your six-player lineup"), h("dl.guide", null, state.lineup.map((g, i) => {
    const gap = Math.max(0, g.need - me.has[i]), few = gap > 0 && g.left <= 3;
    return h("div", null, h("dt", null, `${g.name}${g.need > 1 ? "s" : ""}, ${Math.min(me.has[i], g.need)} of ${g.need}`),
      h("dd" + (gap ? few ? ".few" : "" : ".filled"), null, gap ? `Need ${gap}, ${g.left ? (few ? "only " : "") + num(g.left) : "none"} left` : "Filled"));
  })));
}
// One line about the player on stage, such as "You still need a defender".
function advice(me, p) {
  const i = state.lineup.findIndex((g) => g.positions.includes(p.position)), g = state.lineup[i], gap = g.need - me.has[i];
  const name = g.name.toLowerCase();
  return gap > 1 ? `You still need ${gap} ${name}s` : gap === 1 ? `You still need ${name === "attacker" ? "an" : "a"} ${name}` : `You have enough ${name}s already`;
}

// What a bid means for the captain's money. Always three rows, so the buttons never move.
function moneyGuide(me, leads) {
  const s = state, pay = leads ? s.price : s.next_bid, need = Math.max(0, s.min_squad - me.size - 1);
  const row = (label, value) => h("div", null, h("dt", null, label), h("dd", null, value));
  return h("dl.guide", null,
    row(leads ? "If another team bids" : `If you bid ${num(pay)}, the next bid is`, num(leads ? s.next_bid : s.bid_after)),
    row(`If you win at ${num(pay)}, you have left`, `${num(me.purse - pay)}${need ? ` for ${need} more` : ""}`),
    row("Your limit for this player", num(me.max_bid)));
}

function bidPage() {
  const s = state, p = s.player, me = team(myTeam);
  if (!me) return h("p.empty", null, "Your team was removed. Ask the auctioneer.");
  const top = h("header.me", { colour: me.colour }, logo(me), h("div", null, h("h1", null, me.name), h("p", null, `${num(me.purse)} left, ${people(me.size)}`)));
  if (!p) return h("div.phone", null, top, between(), lineup(me));

  const leads = s.leader_id === me.id, open = s.state === "running" && !timeUp();
  let say = "", can = false;
  if (s.state === "sold") say = leads ? `${p.name} is yours for ${num(s.price)}` : `Sold to ${team(s.leader_id).name}`;
  else if (s.state === "unsold") say = "Nobody bought this player";
  else if (timeUp()) say = leads ? "Time's up. You have the winning bid" : "Time's up";
  else if (me.full) say = "Your squad is full";
  else if (!leads && me.max_bid < s.next_bid) say = `The most you can bid is ${num(me.max_bid)}, so you can still fill your squad`;
  else if (s.state === "ready") say = "Get ready. The auctioneer will start the timer";
  else if (s.state === "paused") say = leads ? "Paused. You have the highest bid" : "Paused by the auctioneer";
  else if (leads) say = "You have the highest bid";
  else {
    can = open;
    say = s.passes.includes(me.id) ? "You said no. You can still bid" : advice(me, p);
  }
  const over = s.state === "sold" || s.state === "unsold";
  return h("div.phone", null, top, nowUp(p), holds(), h("div.act", null,
    h("p.say", { "aria-live": "polite" }, say),
    over ? null : h("button.btn.bidbtn", { type: "button", disabled: !can || busy || !online, onclick: () => bid(p.id, s.next_bid) },
      leads ? "Bid" : `Bid ${num(s.next_bid)}`),
    over || leads ? null : h("button.btn.line.nobtn", { type: "button", disabled: s.passes.includes(me.id) || timeUp() || busy || !online, onclick: () => send("no", { player_id: p.id }) }, "No")),
    over || me.full || (!leads && me.max_bid < s.next_bid) ? null : moneyGuide(me, leads), lineup(me));
}

function followPage() {
  const s = state;
  return h("div.phone", null, s.player ? [nowUp(s.player), holds(), s.state === "ready" ? h("p.help", null, "Get ready. Bidding hasn't started.") : s.state === "paused" ? h("p.help", null, "Paused.") : null] : between(),
    h("h3", null, "Teams"),
    h("ul.list", null, s.teams.map((t) => h("li", null, logo(t, ".small"), h("span.grow", null, h("b", null, t.name), h("span", null, people(t.size))), h("b", null, num(t.purse))))));
}

function screenPage() {
  const s = state, p = s.player, leader = team(s.leader_id);
  let stage;
  if (!p && !s.counts.sold && !s.counts.unsold && s.round === 1) {
    const address = root.dataset.address;
    stage = h("div.welcome", null, h("div", null, h("h1", null, s.tournament),
      address ? [h("p", null, "Captains and spectators, open this on your phone:"), h("p.address", null, address.replace(/^https?:\/\/|\/$/g, ""))]
        : h("p", null, "This computer isn't on a network, so phones can't join yet. Connect to Wi-Fi and reload.")), address && qr());
  } else if (!p) {
    stage = h("div.flood", { colour: "var(--red)" }, h("strong.big.word", { style: "font-size:8vw" }, finished() ? "That's everyone" : s.counts.waiting ? `Round ${s.round}` : `End of round ${s.round}`),
      h("p", null, s.counts.waiting ? "The next position is coming up" : `${people(s.counts.sold)} sold`));
  } else if (s.state === "sold" || s.state === "unsold") {
    const sold = s.state === "sold", key = s.state + p.id, first = shown.flood !== key;
    shown.flood = key;
    stage = h("div.flood" + (first ? ".in" : ""), { colour: sold ? leader.colour : "#3a3d48" }, sold && logo(leader),
      h("strong.big.word", null, sold ? "SOLD" : "UNSOLD"), h("p", null, p.name + (sold ? ` to ${leader.name} for ${num(s.price)}` : "")));
  } else {
    const word = s.state === "paused" ? "Paused" : s.state === "ready" ? "Get ready" : timeUp() ? "Time's up" : leader ? "" : "Who opens?";
    stage = h("div.stage", null,
      h("div.who", null, face(p, leader ? leader.colour : undefined), h("div", null, h("h1", null, p.name), h("p.role", null, about(p)), stats(p))),
      h("div.bidside", { colour: leader && leader.colour }, h("p", null, s.price === null ? "Base price" : word || "Current bid"), price(".price"),
        h("div.holder", null, leader && logo(leader), h("strong.big.team", null, leader ? leader.name : word)), clock()));
  }
  if (!s.player || s.state === "ready") shown.flood = null;
  return h("main.screen", null,
    h("div.screen-top", null, h("strong", null, s.tournament), s.position && h("strong.now-position", null, `${s.position}s`), h("span", null, `${s.counts.sold} of ${s.counts.total} sold`)),
    stage.classList.contains("stage") ? stage : h("div.stage", null, stage),
    h("ul.purses", { style: `--n:${s.teams.length || 1}` }, s.teams.map((t) => h("li", { colour: t.colour }, h("b", null, t.name), h("strong.big", null, num(t.purse)), h("small", null, people(t.size))))));
}

function qr() {
  const code = qrcode(0, "M");
  code.addData(root.dataset.address);
  code.make();
  const box = h("div.qr", { role: "img", "aria-label": "QR code for the address" });
  box.innerHTML = code.createSvgTag({ cellSize: 4, margin: 0, scalable: true }); // made by our own file from our own address
  return box;
}

const pages = { auction: auctionPage, bid: bidPage, follow: followPage, screen: screenPage };

function draw() {
  if (!state) return;
  if (held) {
    owed = true; // changing a button under a finger would lose the press
    return;
  }
  wasUp = timeUp();
  const focused = document.activeElement && root.contains(document.activeElement) ? document.activeElement.textContent : null;
  const parts = [online ? null : h("p.offline", { role: "alert" }, "Connection lost. Trying again."), pages[page]()].filter(Boolean);
  // Leave the page alone when it would look the same, so a button isn't swapped out under a thumb.
  const html = parts.map((el) => el.outerHTML).join("").replace(/ (pop|in)"/g, '"');
  if (html === shown.html) return tick();
  shown.html = html;
  root.replaceChildren(...parts);
  if (focused) [...root.querySelectorAll("button:not(:disabled)")].find((b) => b.textContent === focused)?.focus({ preventScroll: true });
  tick();
}

let letGo;
function release() {
  clearTimeout(letGo);
  letGo = setTimeout(() => {
    held = false;
    if (owed) draw();
    owed = false;
  });
}
root.addEventListener("pointerdown", (e) => {
  if (!e.target.closest("button")) return;
  held = true;
  clearTimeout(letGo);
  letGo = setTimeout(release, 500); // never hold the page back for long
});
addEventListener("pointerup", release);
addEventListener("pointercancel", release);

// The auctioneer's keyboard. Space only starts, pauses and resumes; it never sells.
if (page === "auction") {
  document.addEventListener("keydown", (e) => {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || !state || e.target.closest("input, select, textarea, a")) return;
    const key = e.key.toLowerCase();
    if (key === " ") {
      e.preventDefault();
      const action = { ready: "start", running: timeUp() ? null : "pause", paused: "resume" }[state.state];
      if (action) press(action);
      return;
    }
    const action = { s: "sold", u: "unsold", z: "undo", r: "restart", n: "next" }[key];
    if (action === "undo" && state.price === null) return;
    if (action && (state.player || action === "next")) press(action, action === "undo" ? { amount: state.price } : undefined);
  });
}

apply(JSON.parse(document.getElementById("state").textContent));
setInterval(tick, 100);
stayAwake();
listen();
