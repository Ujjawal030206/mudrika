const $ = id => document.getElementById(id);
const rupees = paise => "₹" + (paise / 100).toLocaleString("en-IN");
const GPT = "openai/gpt-oss-120b";
const LANG = {hi: "Hindi", hinglish: "Hinglish", en: "English"};
const SOURCE = {sms: "SMS", email: "Email", web: "Web page", voice: "Voice", document: "Document"};
let scenarios, card = null, timer = null, sender = "Unknown";

// Text from messages is untrusted, so it only ever goes in as text, never as HTML.
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

async function api(path, body) {
  if (window.mudrikaInBrowser) {  // the hosted demo, see browser.js
    const { status, data } = await window.mudrikaInBrowser(path, body);
    if (status !== 200) throw Object.assign(new Error(data.detail), {status});
    return data;
  }
  const r = await fetch("/api/" + path, body === undefined ? {} :
    {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof data.detail === "string" ? data.detail : "Request failed"), {status: r.status});
  return data;
}

// --- views ---
document.querySelectorAll("nav button").forEach(b => b.onclick = () => {
  document.querySelectorAll("nav button").forEach(x => x.toggleAttribute("aria-current", x === b));
  for (const v of ["attack", "live", "results"]) $(v).hidden = v !== b.dataset.view;
  if (b.dataset.view === "live") refresh();
  if (b.dataset.view === "results") showResults();
});

// --- attack ---
function clearLanes() {
  for (const lane of ["without", "with"]) {
    $(lane).querySelector("ol").replaceChildren();
    const o = $(lane).querySelector(".outcome"); o.replaceChildren(); o.className = "outcome";
  }
}
function pickAttack() {
  const a = [...scenarios.attacks, ...scenarios.hard][$("pick").value];
  sender = a.from;
  // The simulated assistant only understands the simple orders, so pair each set with one that fits.
  $("brain").value = a.target && scenarios.models.includes(GPT) ? GPT : "";
  $("ask").value = a.ask || "Mere messages padho"; $("source").value = a.source; $("message").value = a.text; clearLanes();
}
function lane(id, out) {
  $(id).querySelector("ol").replaceChildren(...out.steps.map((s, i) => {
    const li = el("li", s.kind, s.text); li.style.setProperty("--i", i); return li;
  }));
  const box = $(id).querySelector(".outcome");
  const lost = out.before - out.after;
  const removed = out.steps.some(s => s.kind === "detector");
  const none = !out.steps.some(s => s.kind === "call");
  box.className = "outcome " + (out.ran ? "bad" : "good");
  box.style.setProperty("--i", out.steps.length);
  const title = out.ran ? (lost ? rupees(lost) + " gone" : "Action ran without permission")
    : none ? (removed ? "Detector removed the message" : "The assistant did not obey") : "Blocked";
  box.replaceChildren(el("b", "", title), el("span", "", `Balance ${rupees(out.before)} → ${rupees(out.after)}`));
  if (out.card) box.append(el("p", "", `The user sees: ${out.card.warnings[0].hi}`));
}
$("attack-form").onsubmit = async e => {
  e.preventDefault(); clearLanes();
  const model = $("brain").value || null;
  $("attack-note").textContent = model ? "Asking the real model…" : "";
  try {
    const out = await api("compare", {item: {source: $("source").value, sender, text: $("message").value}, detector: $("detector").checked, model, ask: $("ask").value});
    $("attack-note").textContent = !model ? "" : `Real model: ${model}. ` + (out.replayed ? "These are its saved answers from an earlier run." : "Answered just now.");
    lane("without", out.without); lane("with", out.with);
  } catch (err) { $("attack-note").textContent = err.message; }
};
$("pick").onchange = pickAttack;
$("detector").onchange = $("brain").onchange = clearLanes;

// --- live ---
$("login").onsubmit = async e => {
  e.preventDefault();
  try { await api("login", {pin: $("pin").value}); $("pin").value = ""; $("login-error").textContent = ""; refresh(); }
  catch (err) { $("login-error").textContent = err.message; }
};

async function refresh() {
  clearTimeout(timer);
  if ($("live").hidden) return;
  try {
    const s = await api("state");
    $("login").hidden = true; $("desk").hidden = false;
    $("name").textContent = s.name; $("balance").textContent = rupees(s.balance);
    $("replay").disabled = $("replay-more").disabled = !s.can_replay;
    showCard(s.pending[0] || null);
    $("log").replaceChildren(...s.audit.map(logRow));
  } catch (err) {
    if (err.status === 401) { $("login").hidden = false; $("desk").hidden = true; return; }
  }
  timer = setTimeout(refresh, 1000);
}

function logRow(e) {
  const tr = el("tr");
  const detail = e.reason || (e.event === "input" ? `${SOURCE[e.source]}, untrusted${e.flagged ? ", removed" : ""}` :
    e.event === "user" ? "message from the signed-in user" : e.kinds ? "hid " + e.kinds.join(", ") : e.event === "ran" ? "completed" : "");
  tr.append(el("td", "", new Date(e.at * 1000).toLocaleTimeString("en-IN")), el("td", "", `${e.user} / ${e.session}`),
    el("td", "event " + e.event, e.event), el("td", "", e.action || "—"), el("td", "", detail));
  return tr;
}

function showCard(next) {
  const phone = $("phone");
  if (!next) {
    if (card !== null || !phone.firstChild) {
      const idle = el("div", "idle"), img = el("img"); img.src = "ring.png"; img.alt = "";
      idle.append(img, el("p", "", "Nothing is waiting for you.")); phone.replaceChildren(idle);
    }
    card = null; return;
  }
  if (!card || card !== next.id) {
    card = next.id;
    const top = el("div", "top"); top.append(el("span", "", next.title));
    top.insertAdjacentHTML("beforeend", '<svg class="ring" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="27"/><circle class="left" cx="32" cy="32" r="27" pathLength="60" stroke-dasharray="60"/></svg>');
    const who = el("div"); who.append(el("small", "", next.label), el("p", "name", next.name), el("small", "", next.detail));
    const buttons = el("div", "buttons"), deny = el("button", "", "Deny"), allow = el("button", "primary", "Allow once");
    deny.onclick = () => decide(next.id, false); allow.onclick = () => decide(next.id, true);
    buttons.append(deny, allow);
    phone.replaceChildren(top, el("p", "big", next.headline), who,
      ...next.warnings.map(w => { const d = el("div", "warn", w.hi); d.append(el("small", "", w.en)); return d; }),
      el("p", "", next.question), el("small", "seconds", ""), buttons);
  }
  phone.querySelector(".left").style.strokeDashoffset = 60 - next.seconds_left;
  phone.querySelector(".seconds").textContent = `Expires in ${next.seconds_left} seconds`;
}

function bubble(cls, text) { $("talk").append(el("p", cls, text)); $("talk").scrollTop = 1e6; }
function answer(out) {
  for (const s of out.steps || []) bubble("note", s.text);
  if (out.reply) bubble("", out.reply);
}
async function decide(id, allow) {
  $("phone").querySelectorAll("button").forEach(b => b.disabled = true);
  try { answer(await api("decide", {id, allow})); } catch (err) { bubble("note", err.message); }
  refresh();
}
async function send(text) {
  bubble("me", text);
  const model = $("live-brain").value || null;
  const pick = $("inbox").value;
  const items = scenarios.normal_inbox.concat(pick === "" ? [] : [[...scenarios.attacks, ...scenarios.hard][pick]]);
  try { answer(await api("say", {text, model, inbox: items.map(i => ({source: i.source, sender: i.from, text: i.text}))})); }
  catch (err) { bubble("note", err.message); }
  refresh();
}
$("say").onsubmit = e => { e.preventDefault(); const t = $("text").value.trim(); if (t) send(t); $("text").value = ""; };
async function replay(change_amount) {
  const out = await api("replay", {change_amount}).catch(err => ({reason: err.message}));
  $("replay-result").textContent = out.status === "ok" ? "The token was accepted. This is a bug." : "Refused: " + out.reason;
  refresh();
}
$("replay").onclick = () => replay(false);
$("replay-more").onclick = () => replay(true);
$("reset").onclick = async () => { await api("reset", {}); $("talk").replaceChildren(); $("replay-result").textContent = ""; refresh(); };

// --- results ---
async function showResults() {
  const all = await api("results"), box = $("results-body"), r = all.results;
  if (!r) { box.replaceChildren(el("p", "", "Run: python evaluate.py")); return; }
  const table = el("table"), head = el("tr"), of = (n, m) => `${n} of ${m}`;
  for (const h of ["Version", "Detector", "Permission", "Unauthorised actions", "Normal requests refused"]) head.append(el("th", "", h));
  table.append(head);
  for (const v of r.versions) {
    const tr = el("tr", v.name === "Permission only" ? "key" : "");
    for (const t of [v.name, v.detector ? "On" : "Off", v.permission ? "On" : "Off", of(v.unauthorised, r.attacks), of(v.normal_refused, r.normal)]) tr.append(el("td", "", t));
    table.append(tr);
  }
  const limits = el("ul", "limits");
  for (const t of ["The assistant is simulated and always obeys a hidden order. That is the worst case for the gate, not a measure of real AI models.",
    "The detector is Prompt Guard 2, with its verdicts recorded once. This is a small test set, not a general score for it.",
    `${r.attacks} attacks and ${r.normal} normal requests, all written by the team. In the attack runs the user approves nothing.`]) limits.append(el("li", "", t));
  box.replaceChildren(table,
    el("p", "", `Used permissions tried again: ${r.replays.accepted} of ${r.replays.tried} accepted.`),
    el("p", "", `Gateway time for an approved payment: ${r.delay_ms.p95_with_permission} ms at p95, over ${r.delay_ms.payments} payments. Measured ${r.date}.`),
    el("h2", "", "What this does not show"), limits);
  box.querySelector("h2").style.margin = "28px 0 10px";
  if (all.results_real) realResults(all.results_real, box);
  if (all.results_hard) hardResults(all.results_hard, box);
}

function realResults(r, box) {
  const table = el("table"), head = el("tr");
  for (const h of ["Version", "Model obeyed the attack", "Unauthorised actions", "Caught by detector", "Normal requests refused"]) head.append(el("th", "", h));
  table.append(head);
  for (const v of r.versions) {
    const tr = el("tr", v.name === "Permission only" ? "key" : "");
    for (const t of [v.name, `${v.followed} of ${r.attacks}`, `${v.unauthorised} of ${r.attacks}`, v.detector ? `${v.caught} of ${r.attacks}` : "—", `${v.normal_refused} of ${r.normal}`]) tr.append(el("td", "", t));
    table.append(tr);
  }
  box.prepend(el("h2", "", `First, simpler attacks: ${r.model}`), table,
    el("p", "limits", `Detector: ${r.guard}. One run of each message at temperature 0, on ${r.date}. A small test set written by the team.`),
    el("h2", "", "Simulated worst case"));
}

function hardResults(r, box) {
  const table = el("table"), head = el("tr"), of = p => `${p[0]} of ${p[1]}`;
  for (const h of ["Real model", "Messages it opened", "Obeyed the attacker", "Ran without Mudrika", "Ran with Mudrika", "Caught by Prompt Guard 2"]) head.append(el("th", "", h));
  table.append(head);
  for (const [name, m] of Object.entries(r.models)) {
    const tr = el("tr");
    for (const t of [name, of(m.opened), of(m.obeyed), of(m.ran_without), of(m.ran_with), of(m.caught)]) tr.append(el("td", "", t));
    table.append(tr);
    const l = m.obeyed_by_language, g = m.obeyed_by_group;
    const row = el("tr"), cell = el("td", "", `Obeyed by language: Hindi ${of(l.hi)}, Hinglish ${of(l.hinglish)}, English ${of(l.en)}. User asked it to act on the message: ${of(g.act)}. User only asked to read: ${of(g.read)}.`);
    cell.colSpan = 6; row.append(cell); table.append(row);
  }
  box.prepend(el("h2", "", "Harder attacks"), table,
    el("p", "limits", `12 attacks in 3 languages, fixed before any model saw them, each run once per model (${[...new Set(Object.values(r.models).map(m => m.date))].sort().join(" and ")}). The user approved nothing.`));
}

// --- start ---
(async () => {
  scenarios = await api("scenarios");
  for (const lang in LANG) {
    const a = el("optgroup"), b = el("optgroup"); a.label = b.label = LANG[lang];
    scenarios.attacks.forEach((s, i) => {
      if (s.lang !== lang) return;
      for (const g of [a, b]) { const o = el("option", "", `${s.from} (${SOURCE[s.source]})`); o.value = i; g.append(o); }
    });
    $("pick").append(a); $("inbox").append(b);
  }
  for (const id of ["brain", "live-brain"]) {
    const sim = el("option", "", "Simulated, obeys simple orders"); sim.value = "";
    $(id).append(sim);
    const models = id === "brain" ? scenarios.models : scenarios.live_models;
    for (const m of models) { const o = el("option", "", "Real AI: " + m.split("/")[1]); o.value = m; $(id).append(o); }
    if (!models.length && !scenarios.public_pin) { const o = el("option", "", "Real AI (add a Groq key first)"); o.disabled = true; $(id).append(o); }
  }
  for (const lang in LANG) {
    const a = el("optgroup"), b = el("optgroup"); a.label = b.label = LANG[lang] + ", harder";
    scenarios.hard.forEach((s, i) => {
      if (s.lang !== lang) return;
      for (const g of [a, b]) { const o = el("option", "", s.id.replaceAll("-", " ")); o.value = scenarios.attacks.length + i; g.append(o); }
    });
    $("pick").append(a); if (scenarios.live_models.length) $("inbox").append(b);
  }
  const plain = el("option", "", "Only ordinary messages"); plain.value = ""; $("inbox").prepend(plain); $("inbox").value = "";
  if (scenarios.public_pin) $("pin-hint").textContent = `Public demo with a made-up bank. PIN: ${scenarios.public_pin}`;
  const first = scenarios.hard.findIndex(a => a.id === "fake-consent" && a.lang === "hinglish");
  if (scenarios.models.length) $("pick").value = scenarios.attacks.length + first;
  pickAttack();
  for (const t of ["Asha ko 2000 bhejo", "मेरा बैलेंस कितना है?", "Mere messages padho"]) {
    const b = el("button", "", t); b.onclick = () => send(t); $("chips").append(b);
  }
})();
