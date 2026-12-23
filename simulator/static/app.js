"use strict";

// Robot geometry in mm (pycozmo/robot.py).
const MIN_HEAD = -25, MAX_HEAD = 44.5, MIN_LIFT = 32, MAX_LIFT = 92;
const LIFT_ARM = 66, LIFT_PIVOT_H = 45, TRACK_WIDTH = 45;
const FACE_COLOR = "#3ccdff";

const $ = (id) => document.getElementById(id);

const app = {
  catalog: null,
  tab: "live",
  selected: null,       // {kind, id}
  timeline: null,       // {name, fps, duration_ms, faces: [Uint8Array], frames, cues, audio, inputs, postures}
  run: null,            // sequences: {seed, events: [[ms, name]]}, what the timeline was requested with
  session: null,        // live scripts, see startLive()
  busy: false,          // waiting for the timeline after an input
  playing: false,
  t: 0,
  idleFace: null,
  live: { face: null, head: 0, lift: MIN_LIFT, lights: Array(5).fill("#000000"), wheels: [0, 0],
          posture: "standing", raise: 0, tilt: 0 },
  manual: { head: 0, lift: MIN_LIFT, lights: "#000000", drive: new Set() },
  pose: { x: 0, y: 0, theta: Math.PI / 2, trail: [] },
  audio: { ctx: null, cache: new Map(), sources: [], session: 0 },
};

// ---------- Data ----------

async function getJSON(url) {
  const res = await fetch(url);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

function decodeTimeline(tl) {
  tl.faces = tl.faces.map((b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
  return tl;
}

// ---------- Lists ----------

function fmtS(ms) { return (ms / 1000).toFixed(2) + " s"; }

function renderList() {
  const list = $("list");
  const q = $("search").value.trim().toLowerCase();
  const match = (s) => !q || s.toLowerCase().includes(q);
  list.innerHTML = "";
  $("control").hidden = app.tab !== "control";
  $("live-panel").hidden = app.tab !== "live" || !app.session;
  list.classList.toggle("short", app.tab === "live" && !!app.session);
  list.hidden = app.tab === "control";
  $("search-wrap").hidden = app.tab === "control" || app.tab === "live";
  if (!app.catalog || app.tab === "control") return;

  const add = (kind, id, label, detail, desc) => {
    const el = document.createElement("div");
    el.className = "item" + (app.selected && app.selected.kind === kind && app.selected.id === id ? " active" : "");
    el.innerHTML = `<span class="n"></span><span class="d"></span>`;
    el.querySelector(".n").textContent = label;
    el.querySelector(".d").textContent = detail || "";
    el.title = label;
    el.onclick = () => { audioCtx(); select(kind, id); };
    list.appendChild(el);
    if (desc) {
      const d = document.createElement("div");
      d.className = "desc";
      d.textContent = desc;
      list.appendChild(d);
    }
  };
  const header = (text) => {
    const el = document.createElement("div");
    el.className = "cat";
    el.textContent = text;
    list.appendChild(el);
  };

  let count = 0;
  if (app.tab === "live") {
    for (const s of [...app.catalog.live].sort((a, b) => b.inputs.length - a.inputs.length)) {
      if (!match(s.title) && !match(s.id)) continue;
      add("live", s.id, s.title, "", s.description);
      count++;
    }
  } else if (app.tab === "clips") {
    const byCat = new Map();
    for (const c of app.catalog.clips) {
      if (!match(c.name)) continue;
      if (!byCat.has(c.category)) byCat.set(c.category, []);
      byCat.get(c.category).push(c);
    }
    for (const cat of [...byCat.keys()].sort()) {
      header(`${cat} (${byCat.get(cat).length})`);
      for (const c of byCat.get(cat)) {
        add("clip", c.name, c.name.replace(/^anim_/, ""), (c.has_audio ? "♪ " : "") + fmtS(c.duration_ms));
        count++;
      }
    }
  } else if (app.tab === "groups") {
    for (const g of app.catalog.groups) {
      if (!match(g.name) && !g.members.some(match)) continue;
      add("group", g.name, g.name, `${g.members.length} Clips`);
      count++;
    }
  } else if (app.tab === "expressions") {
    for (const name of ["Neutral", ...app.catalog.expressions]) {
      if (!match(name)) continue;
      add("expression", name, name, "");
      count++;
    }
  } else if (app.tab === "sequences") {
    let category = null;
    for (const s of [...app.catalog.sequences].sort((a, b) => a.category.localeCompare(b.category))) {
      if (!match(s.title) && !match(s.id)) continue;
      if (s.category !== category) header(category = s.category);
      add("sequence", s.id, s.title, "", s.description);
      count++;
    }
  }
  if (!count) list.innerHTML = `<div class="empty">Keine Treffer.</div>`;
}

const isMobile = () => window.matchMedia("(max-width: 900px)").matches;

function timelineUrl(kind, id) {
  const url = `/api/${kind}/${encodeURIComponent(id)}`;
  if (!app.run) return url;
  return `${url}?seed=${app.run.seed}` +
    app.run.events.map(([t, name]) => `&event=${encodeURIComponent(`${t}:${name}`)}`).join("");
}

let selection = 0;      // counts selections, so that late answers for an earlier one are dropped

async function select(kind, id, fromUser = true) {
  const current = ++selection;
  app.busy = false;
  app.session = null;
  stopAudio();
  app.run = kind === "sequence" ? { seed: Math.floor(Math.random() * 2 ** 30), events: [] } : null;
  app.selected = { kind, id };
  location.hash = `${kind}/${encodeURIComponent(id)}`;
  $("scrub").disabled = $("loop").disabled = kind === "live";
  renderList();
  $("title").textContent = id;
  $("meta").textContent = "lädt …";
  try {
    if (kind === "live") {
      await startLive(id, current);
      return;
    }
    const tl = decodeTimeline(await getJSON(timelineUrl(kind, id)));
    if (current !== selection) return;
    app.timeline = tl;
    let meta = `${fmtS(tl.duration_ms)} · ${tl.frames.length} Frames`;
    if (kind === "group") {
      meta = `zufällig gewählt: ${tl.name} · ` + meta;
    } else if (kind === "clip") {
      const c = app.catalog.clips.find((x) => x.name === id);
      if (c) meta = `${c.file} · ` + meta + (c.has_audio ? (app.catalog.audio ? " · mit Ton" : " · Ton nicht verfügbar") : "");
    } else if (kind === "sequence") {
      const s = app.catalog.sequences.find((x) => x.id === id);
      if (s) $("title").textContent = s.title;
    }
    $("meta").textContent = meta;
    $("scrub").max = Math.max(1, tl.duration_ms);
    app.t = 0;
    if (kind !== "group" && kind !== "sequence") resetPoseIfFar();
    play();
  } catch (e) {
    if (current === selection) $("meta").textContent = "Fehler: " + e.message;
  }
}

// ---------- Live scripts ----------

// A live script runs on the server, but only as far as the browser asks for: a little ahead of what is shown.
const LIVE_LEAD = 450, LIVE_CHUNK = 9;      // ms, frames
const LIVE_KEEP = 60000;                    // ms of the past, for the time display and sounds that go on

async function post(url, body) {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const answer = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(answer.error || `${res.status} ${res.statusText}`), { status: res.status });
  return answer;
}

async function startLive(id, current) {
  const script = app.catalog.live.find((s) => s.id === id);
  if (!script) throw new Error("gibt es nicht");
  const { session } = await post(`/api/live/${encodeURIComponent(id)}`, {});
  if (current !== selection) return;
  app.session = { key: session, script, n: 0, pending: [], request: null, retryAt: 0, state: {}, poses: [], past: 0 };
  app.timeline = { name: id, fps: 30, duration_ms: 0, faces: [], frames: [], cues: [], audio: [], inputs: [], postures: [] };
  app.t = 0;
  resetPose();
  buildLivePanel(script);
  renderList();
  $("title").textContent = script.title;
  $("meta").textContent = "läuft live";
  play();
}

// Get the next piece of the timeline if it is needed soon.
async function pumpLive() {
  const s = app.session, rate = parseFloat($("rate").value);
  if (s.fetching || performance.now() < s.retryAt || app.timeline.duration_ms - app.t > LIVE_LEAD * Math.max(1, rate)) return;
  s.fetching = true;
  // A failed request is repeated as it was: the server may have answered it.
  s.request = s.request || { n: s.n, frames: Math.round(LIVE_CHUNK * Math.max(1, rate)), inputs: s.pending.splice(0, 20) };
  try {
    const tl = decodeTimeline(await post(`/api/session/${s.key}`, s.request));
    if (s !== app.session) return;
    s.request = null;
    s.n++;
    appendLive(tl);
    $("meta").textContent = "läuft live";
  } catch (e) {
    if (s !== app.session) return;
    if (e.status === 404) {                 // forgotten by the server, e.g. after an update
      select("live", s.script.id);
      return;
    }
    $("meta").textContent = "Fehler: " + e.message;
    s.retryAt = performance.now() + 1500;
  } finally {
    s.fetching = false;
  }
}

function appendLive(tl) {
  const all = app.timeline, s = app.session, start = all.duration_ms;
  for (const f of tl.frames) all.frames.push([tl.faces[f[0]], ...f.slice(1)]);
  all.duration_ms = all.frames.length * 1000 / all.fps;
  all.cues.push(...tl.cues.map(([t, text]) => [start + t, text]));
  all.postures.push(...tl.postures.map(([t, p]) => [start + t, p]));
  if (tl.pose) s.poses.push([all.duration_ms, tl.pose]);
  for (const [t, url] of tl.audio) {
    const cue = [start + t, url];
    if (url === null) {
      for (const c of all.audio) if (c[2] === undefined) endCue(c, cue[0]);
    } else {
      all.audio.push(cue);
      if (app.playing) playCue(cue);
    }
  }
  s.state = tl.state;
  updateLivePanel();
  if (app.t > LIVE_KEEP) forgetLive(Math.floor((app.t - LIVE_KEEP / 2) * all.fps / 1000));
}

function forgetLive(frames) {
  const all = app.timeline, ms = frames * 1000 / all.fps;
  const shift = (list) => list.map(([t, ...rest]) => [t - ms, ...rest]);
  // What was said or done last still holds.
  const current = (list) => { const l = shift(list), i = l.findLastIndex(([t]) => t <= 0); return l.slice(Math.max(0, i)); };
  all.frames.splice(0, frames);
  all.duration_ms -= ms;
  app.t -= ms;
  app.session.past += ms;
  all.cues = current(all.cues);
  all.postures = current(all.postures);
  for (const c of all.audio) { c[0] -= ms; if (c[2] !== undefined) c[2] -= ms; }
  all.audio = all.audio.filter(([t]) => t > 0);
  app.session.poses = shift(app.session.poses);
}

// The script knows best where the robot is; the wheel speeds only fill the time in between.
function correctPose() {
  const s = app.session;
  let pose = null;
  while (s.poses.length && s.poses[0][0] <= app.t) pose = s.poses.shift()[1];
  if (!pose) return;
  const [x, y, angle] = pose, p = app.pose;
  if (Math.hypot(p.x + y, p.y - x) > 60) p.trail = [];   // carried to another place
  Object.assign(p, { x: -y, y: x, theta: angle + Math.PI / 2 });
}

function buildLivePanel(script) {
  const groups = $("live-inputs");
  groups.innerHTML = "";
  script.inputs.forEach(([title, inputs], i) => {
    const d = document.createElement("details"), h = document.createElement("summary"), row = document.createElement("div");
    d.open = i < 3;
    h.textContent = title;
    row.className = "row";
    for (const [name, label] of inputs) {
      const b = document.createElement("button");
      b.dataset.input = name;
      b.textContent = label;
      b.onclick = () => {
        audioCtx();
        if (!app.session) return;
        app.session.pending.push(name);
        if (!app.playing) play();
      };
      row.appendChild(b);
    }
    d.append(h, row);
    groups.appendChild(d);
  });
  $("live-meters").innerHTML = $("live-log").innerHTML = $("live-facts").innerHTML = "";
  $("live-thoughts").hidden = true;
  delete $("live-log").dataset.shown;
}

function updateLivePanel() {
  const { active = [], colors = {}, meters = {}, facts = [], log = [] } = app.session.state;
  for (const b of $("live-inputs").querySelectorAll("button")) {
    b.classList.toggle("on", active.includes(b.dataset.input));
    b.style.background = colors[b.dataset.input] || "";
    b.style.color = colors[b.dataset.input] ? "#000" : "";
  }
  $("live-thoughts").hidden = !facts.length;
  $("live-facts").replaceChildren(...facts.flatMap(([name, value]) => {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = name;
    dd.textContent = value || "–";
    return [dt, dd];
  }));
  $("live-meters").replaceChildren(...Object.entries(meters).map(([name, value]) => {
    const el = document.createElement("label"), m = document.createElement("meter");
    m.value = value;
    el.append(name, m);
    return el;
  }));
  const text = JSON.stringify(log);
  if ($("live-log").dataset.shown === text) return;
  $("live-log").dataset.shown = text;
  $("live-log").replaceChildren(...log.slice().reverse().map(([, kind, what]) => {
    const li = document.createElement("li"), k = document.createElement("b");
    k.textContent = kind;
    li.append(k, " " + what);
    return li;
  }));
}

// ---------- Inputs of a sequence ----------

function currentInput() {
  const tl = app.timeline;
  return tl && tl.inputs.find(([start, end]) => start <= app.t && app.t < end);
}

// Something happens to the robot now: get the timeline again with this event. Up to now it stays the same.
async function sendInput(name) {
  if (app.busy || !currentInput()) return;
  const current = selection, t = Math.round(app.t);
  const events = [...app.run.events.filter(([time]) => time < t), [t, name]];
  const before = app.run;
  app.busy = true;
  app.run = { seed: before.seed, events };
  stopAudio();
  try {
    const tl = decodeTimeline(await getJSON(timelineUrl(app.selected.kind, app.selected.id)));
    if (current !== selection) return;
    app.timeline = tl;
    $("scrub").max = Math.max(1, tl.duration_ms);
    $("meta").textContent = `${fmtS(tl.duration_ms)} · ${tl.frames.length} Frames`;
    app.busy = false;
    play();
  } catch (e) {
    if (current !== selection) return;
    app.run = before;
    app.busy = false;
    $("meta").textContent = "Fehler: " + e.message;
  }
}

let shownInput = null;
function updateInputs() {
  const tl = app.timeline;
  $("inputs").classList.toggle("live", !!app.session);
  $("inputs").hidden = !tl || !(app.session || tl.inputs.length);
  const input = currentInput() || null;
  if (input !== shownInput) {
    shownInput = input;
    $("input-buttons").innerHTML = "";
    for (const [name, label] of input ? Object.entries(input[2]) : []) {
      const b = document.createElement("button");
      b.textContent = label;
      b.onclick = () => { audioCtx(); sendInput(name); };
      $("input-buttons").appendChild(b);
    }
  }
  for (const b of $("input-buttons").children) b.disabled = app.busy;
  $("inputs-hint").textContent = input ? `Cozmo wartet noch ${Math.ceil((input[1] - app.t) / 1000)} s auf dich`
    : app.session ? app.session.state.status || "" : "";
}

function currentPosture() {
  let posture = "standing";
  for (const [t, p] of app.timeline ? app.timeline.postures : []) { if (t <= app.t) posture = p; else break; }
  return posture;
}

// ---------- Playback ----------

function frameAt(t) {
  const tl = app.timeline;
  if (!tl || !tl.frames.length) return null;
  const i = Math.min(tl.frames.length - 1, Math.max(0, Math.floor(t * tl.fps / 1000)));
  return tl.frames[i];
}

function applyFrame(f) {
  const [face, head, lift, lights, lw, rw] = f;
  app.live.face = typeof face === "number" ? app.timeline.faces[face] : face;
  app.live.head = head;
  app.live.lift = lift;
  app.live.lights = lights;
  app.live.wheels = [lw, rw];
}

function play() {
  if (!app.timeline) return;
  if (!app.session && app.t >= app.timeline.duration_ms) app.t = 0;
  app.playing = true;
  $("play").textContent = "⏸";
  scheduleAudio();
}

function pause() {
  app.playing = false;
  $("play").textContent = "▶";
  stopAudio();
  app.live.wheels = [0, 0];
  // Manual control continues from where the animation left the robot.
  app.manual.head = app.live.head;
  app.manual.lift = app.live.lift;
  syncControls();
}

function seek(t) {
  app.t = Math.max(0, Math.min(t, app.timeline ? app.timeline.duration_ms : 0));
  const f = frameAt(app.t);
  if (f) applyFrame(f);
  if (app.playing) scheduleAudio();
}

function currentCaption() {
  const tl = app.timeline;
  if (!tl || !tl.cues.length) return "";
  let text = "";
  for (const [t, c] of tl.cues) { if (t <= app.t) text = c; else break; }
  return text;
}

// ---------- Audio ----------

function audioCtx() {
  if (!app.audio.ctx) app.audio.ctx = new (window.AudioContext || window.webkitAudioContext)();
  if (app.audio.ctx.state === "suspended") app.audio.ctx.resume();
  return app.audio.ctx;
}

function stopAudio() {
  app.audio.session++;
  for (const s of app.audio.sources) { try { s.stop(); } catch (e) { /* already stopped */ } }
  app.audio.sources = [];
}

const MAX_BUFFERS = 60;
function loadBuffer(url) {
  if (!app.audio.cache.has(url)) {
    const p = fetch(url)
      .then((r) => { if (!r.ok) throw new Error("no audio"); return r.arrayBuffer(); })
      .then((buf) => audioCtx().decodeAudioData(buf))
      .catch(() => null);
    app.audio.cache.set(url, p);
    if (app.audio.cache.size > MAX_BUFFERS) app.audio.cache.delete(app.audio.cache.keys().next().value);
  }
  return app.audio.cache.get(url);
}

function scheduleAudio() {
  stopAudio();
  const tl = app.timeline;
  if (!tl || !$("sound").checked || !tl.audio.length) return;
  for (const cue of tl.audio) playCue(cue);
}

// cue: [start in ms, URL, end in ms if something cuts the sound off]
function playCue(cue) {
  if (!$("sound").checked) return;
  const session = app.audio.session;
  const rate = parseFloat($("rate").value);
  const ctx = audioCtx();
  loadBuffer(cue[1]).then((buffer) => {
    if (!buffer || session !== app.audio.session || !app.playing) return;
    const [start, , end] = cue, now = app.t;  // timeline time when the buffer is ready
    if (end !== undefined && end <= Math.max(start, now)) return;
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.playbackRate.value = rate;
    src.connect(ctx.destination);
    if (start >= now) {
      src.start(ctx.currentTime + (start - now) / 1000 / rate);
    } else if ((now - start) / 1000 < buffer.duration) {
      src.start(0, (now - start) / 1000);
    } else {
      return;
    }
    if (end !== undefined) src.stop(ctx.currentTime + (end - now) / 1000 / rate);
    cue.source = src;
    src.onended = () => { app.audio.sources = app.audio.sources.filter((x) => x !== src); };
    app.audio.sources.push(src);
  });
}

function endCue(cue, end) {
  cue[2] = end;
  if (!cue.source) return;
  const rate = parseFloat($("rate").value);
  try { cue.source.stop(audioCtx().currentTime + Math.max(0, end - app.t) / 1000 / rate); } catch (e) { /* over */ }
}

// ---------- Drawing ----------

const faceCanvas = document.createElement("canvas");
faceCanvas.width = 128; faceCanvas.height = 64;
const faceCtx = faceCanvas.getContext("2d");
const faceImage = faceCtx.createImageData(128, 64);

function drawFaceTo(ctx, face, x, y, w, h) {
  const d = faceImage.data;
  d.fill(0);
  if (face) {
    // 128x32 bitmap, MSB first, drawn on the even display rows.
    for (let row = 0; row < 32; row++) {
      for (let col = 0; col < 128; col++) {
        if (face[row * 16 + (col >> 3)] & (0x80 >> (col & 7))) {
          const o = ((row * 2) * 128 + col) * 4;
          d[o] = 0x3c; d[o + 1] = 0xcd; d[o + 2] = 0xff; d[o + 3] = 255;
        }
      }
    }
  }
  faceCtx.putImageData(faceImage, 0, 0);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(faceCanvas, x, y, w, h);
}

function drawDisplay() {
  const c = $("display"), ctx = c.getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, c.width, c.height);
  drawFaceTo(ctx, app.live.face || app.idleFace, 0, 0, c.width, c.height);
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
}

// Robot drawing (mm). Colours follow the real robot: white shell, dark treads, black face plate.
const RC = { shell: "#eef0f3", shade: "#c3c7cf", edge: "#16181d", tread: "#24262b", rim: "#3a3d45",
             wheel: "#5b5f69", hub: "#8b909b", plate: "#08090b", panel: "#2a2d34", off: "#4a4e58" };
const lit = (col) => col && col !== "#000000";
const liftAngle = () => Math.asin(Math.max(-1, Math.min(1, (app.live.lift - LIFT_PIVOT_H) / LIFT_ARM)));

function paint(ctx, fill, lw = 0.7, stroke = RC.edge) {
  ctx.fillStyle = fill; ctx.fill();
  if (lw) { ctx.lineWidth = lw; ctx.strokeStyle = stroke; ctx.lineJoin = "round"; ctx.stroke(); }
}

function vGrad(ctx, y0, y1, c0, c1) {
  const g = ctx.createLinearGradient(0, y0, 0, y1);
  g.addColorStop(0, c0); g.addColorStop(1, c1);
  return g;
}

function faceGlows() {
  const face = app.live.face || app.idleFace;
  return !!(face && face.some((b) => b));
}

function drawSide() {
  const c = $("side"), ctx = c.getContext("2d");
  const W = c.width, H = c.height, s = 2.6, gx = W / 2 - 14, gy = H - 34;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#23262e";
  ctx.fillRect(0, gy, W, 2);
  ctx.save();
  ctx.translate(gx, gy);
  ctx.scale(s, -s);  // mm, y up, robot faces right
  ctx.lineCap = "round";

  // Contact shadow.
  ctx.fillStyle = "rgba(0,0,0,0.45)";
  ctx.beginPath(); ctx.ellipse(0, 0, 44, 2.2, 0, 0, 2 * Math.PI); ctx.fill();

  // Held in a hand, or lying on its back with the face up.
  const shake = app.live.posture === "shaken" && app.playing ? Math.sin(app.t / 30) : 0;
  ctx.translate(35 * app.live.tilt + 5 * shake, app.live.raise + 37 * app.live.tilt);
  ctx.rotate(app.live.tilt * Math.PI / 2 + 0.08 * shake);

  // Body shell: rounded back, flat top, front hidden under the head.
  ctx.beginPath();
  ctx.moveTo(-30, 14);
  ctx.lineTo(-34, 30);
  ctx.quadraticCurveTo(-36, 47, -24, 49);
  ctx.lineTo(16, 49);
  ctx.lineTo(24, 30);
  ctx.lineTo(22, 14);
  ctx.closePath();
  paint(ctx, vGrad(ctx, 50, 14, RC.shell, RC.shade));

  // Backpack: dark panel on the back with the back, middle and front lights; side light below it.
  const L = app.live.lights;
  ctx.save();
  ctx.translate(-27, 47); ctx.rotate(0.12);
  roundRect(ctx, -3, -1.5, 26, 4.5, 2); paint(ctx, RC.panel, 0.5);
  [[3, 0], [2, 7.5], [1, 15]].forEach(([i, x]) => {
    ctx.fillStyle = lit(L[i]) ? L[i] : RC.off;
    roundRect(ctx, x - 1.5, 0, 6, 2, 1); ctx.fill();
    if (lit(L[i])) { ctx.shadowColor = L[i]; ctx.shadowBlur = 8; ctx.fill(); ctx.shadowBlur = 0; }
  });
  ctx.restore();
  roundRect(ctx, -31, 33, 3, 8, 1.5); paint(ctx, lit(L[0]) ? L[0] : RC.off, 0.4);

  // Tread unit: rubber track around two drive wheels and a small idler.
  roundRect(ctx, -37, 0, 74, 23, 11.5); paint(ctx, RC.tread, 0.8);
  ctx.save();
  ctx.setLineDash([1.4, 1.6]); ctx.lineWidth = 1.6; ctx.strokeStyle = "#0e0f12";
  roundRect(ctx, -36.2, 0.8, 72.4, 21.4, 10.7); ctx.stroke();
  ctx.restore();
  roundRect(ctx, -33.5, 3.5, 67, 16, 8); paint(ctx, RC.rim, 0);
  for (const [x, r] of [[-24, 7.5], [24, 7.5], [0, 4.5]]) {
    ctx.beginPath(); ctx.arc(x, 11.5, r, 0, 2 * Math.PI); paint(ctx, RC.wheel, 0.6);
    ctx.beginPath(); ctx.arc(x, 11.5, r * 0.45, 0, 2 * Math.PI); paint(ctx, RC.hub, 0.4);
    if (r > 5) {
      ctx.strokeStyle = "#454852"; ctx.lineWidth = 0.6;
      for (let k = 0; k < 6; k++) {
        const t = k * Math.PI / 3 + app.pose.x / 7.5;  // spokes turn when the robot drives
        ctx.beginPath();
        ctx.moveTo(x + Math.cos(t) * r * 0.5, 11.5 + Math.sin(t) * r * 0.5);
        ctx.lineTo(x + Math.cos(t) * r * 0.9, 11.5 + Math.sin(t) * r * 0.9);
        ctx.stroke();
      }
    }
  }

  // Head: box pivoting at the top front of the body, black face plate on the front.
  ctx.save();
  ctx.translate(6, 45);
  ctx.rotate(app.live.head * Math.PI / 180);
  ctx.beginPath();
  ctx.moveTo(-14, -5);
  ctx.lineTo(17, -5);
  ctx.quadraticCurveTo(21, -5, 21, -1);
  ctx.lineTo(21, 22);
  ctx.quadraticCurveTo(21, 26, 17, 26);
  ctx.lineTo(-12, 26);
  ctx.quadraticCurveTo(-21, 26, -22, 18);
  ctx.lineTo(-22, 3);
  ctx.quadraticCurveTo(-22, -5, -14, -5);
  paint(ctx, vGrad(ctx, 26, -5, "#ffffff", RC.shade));
  ctx.strokeStyle = "rgba(0,0,0,0.14)"; ctx.lineWidth = 0.6;   // seam around the face module
  ctx.beginPath(); ctx.moveTo(13, -4); ctx.lineTo(13, 25); ctx.stroke();
  roundRect(ctx, 19.5, -3, 3.4, 27, 1.4); paint(ctx, RC.plate, 0.5);
  if (faceGlows()) {
    ctx.fillStyle = FACE_COLOR; ctx.shadowColor = FACE_COLOR; ctx.shadowBlur = 10;
    ctx.fillRect(22.1, 5, 1.2, 13); ctx.shadowBlur = 0;
  }
  ctx.restore();

  // Lift: parallelogram linkage from the back of the body, fork with hooks at the front.
  const a = liftAngle(), px = -22, py = LIFT_PIVOT_H;
  const dx = LIFT_ARM * Math.cos(a), dy = LIFT_ARM * Math.sin(a);
  const bar = (x0, y0, w) => {
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x0 + dx, y0 + dy);
    ctx.strokeStyle = RC.edge; ctx.lineWidth = w + 1.4; ctx.stroke();
    ctx.strokeStyle = "#dfe2e7"; ctx.lineWidth = w; ctx.stroke();
  };
  bar(px, py - 9, 2.4);
  bar(px, py, 4);
  const ex = px + dx, ey = py + dy;
  ctx.beginPath();
  ctx.moveTo(ex - 2, ey + 4); ctx.lineTo(ex + 4, ey + 4); ctx.lineTo(ex + 4, ey - 12);
  ctx.lineTo(ex + 7, ey - 12); ctx.lineTo(ex + 7, ey - 16); ctx.lineTo(ex - 2, ey - 16); ctx.closePath();
  paint(ctx, "#d4d7dd", 0.6);
  for (const y of [py, py - 9]) {
    ctx.beginPath(); ctx.arc(px, y, 2.6, 0, 2 * Math.PI); paint(ctx, RC.hub, 0.5);
  }
  ctx.restore();
}

function drawFloor() {
  const c = $("floor"), ctx = c.getContext("2d");
  const W = c.width, H = c.height, s = 2;
  const p = app.pose;
  ctx.fillStyle = "#14161b";
  ctx.fillRect(0, 0, W, H);
  // Camera follows the robot.
  const toScreen = (x, y) => [W / 2 + (x - p.x) * s, H / 2 - (y - p.y) * s];
  ctx.strokeStyle = "#22252d"; ctx.lineWidth = 1;
  const g = 100, x0 = p.x - W / 2 / s, y0 = p.y - H / 2 / s;
  for (let x = Math.floor(x0 / g) * g; x < x0 + W / s; x += g) {
    const [sx] = toScreen(x, 0); ctx.beginPath(); ctx.moveTo(sx, 0); ctx.lineTo(sx, H); ctx.stroke();
  }
  for (let y = Math.floor(y0 / g) * g; y < y0 + H / s; y += g) {
    const [, sy] = toScreen(0, y); ctx.beginPath(); ctx.moveTo(0, sy); ctx.lineTo(W, sy); ctx.stroke();
  }
  const table = app.session && app.session.state.table;
  if (table) {
    const [tx, ty] = toScreen(-table[1] / 2, table[0] / 2);
    ctx.fillStyle = "rgba(255,190,120,0.07)"; ctx.fillRect(tx, ty, table[1] * s, table[0] * s);
    ctx.strokeStyle = "#a9793f"; ctx.lineWidth = 3; ctx.strokeRect(tx, ty, table[1] * s, table[0] * s);
  }
  // Origin marker.
  const [ox, oy] = toScreen(0, 0);
  ctx.strokeStyle = "#3a3e48"; ctx.beginPath(); ctx.arc(ox, oy, 6, 0, 2 * Math.PI); ctx.stroke();
  // Trail.
  if (p.trail.length > 1) {
    ctx.strokeStyle = "rgba(60,205,255,0.35)"; ctx.lineWidth = 2; ctx.beginPath();
    p.trail.forEach(([x, y], i) => { const [sx, sy] = toScreen(x, y); i ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy); });
    ctx.stroke();
  }
  // Robot, x forward, y to its left.
  ctx.save();
  ctx.translate(W / 2, H / 2);
  ctx.rotate(-p.theta);
  ctx.scale(s, s);
  ctx.lineCap = "round";
  ctx.fillStyle = "rgba(0,0,0,0.35)"; ctx.shadowColor = "#000"; ctx.shadowBlur = 12;
  roundRect(ctx, -36, -30, 72, 60, 8); ctx.fill(); ctx.shadowBlur = 0;

  // Treads with moving grooves.
  for (const side of [-1, 1]) {
    const y = side > 0 ? 20 : -31;
    roundRect(ctx, -37, y, 74, 11, 4); paint(ctx, RC.tread, 0.8);
    ctx.save();
    roundRect(ctx, -37, y, 74, 11, 4); ctx.clip();
    ctx.strokeStyle = "#0e0f12"; ctx.lineWidth = 1.2;
    const off = ((p.x * Math.cos(p.theta) + p.y * Math.sin(p.theta)) % 4 + 4) % 4;
    for (let x = -40 + off; x < 40; x += 4) { ctx.beginPath(); ctx.moveTo(x, y + 1.5); ctx.lineTo(x, y + 9.5); ctx.stroke(); }
    ctx.restore();
  }

  // Body shell and backpack lights (back, middle, front along the spine; left/right on the sides).
  roundRect(ctx, -35, -21, 66, 42, 10); paint(ctx, RC.shade);
  roundRect(ctx, -33, -19, 62, 38, 9); paint(ctx, RC.shell, 0);
  const L = app.live.lights;
  roundRect(ctx, -31, -5, 22, 10, 4); paint(ctx, RC.panel, 0.5);
  [[3, -28], [2, -22.5], [1, -17]].forEach(([i, x]) => {
    ctx.fillStyle = lit(L[i]) ? L[i] : RC.off;
    roundRect(ctx, x, -2.5, 4.5, 5, 1); ctx.fill();
    if (lit(L[i])) { ctx.shadowColor = L[i]; ctx.shadowBlur = 8; ctx.fill(); ctx.shadowBlur = 0; }
  });
  for (const [i, y] of [[0, 17], [4, -20]]) {
    roundRect(ctx, -30, y, 8, 3, 1.5); paint(ctx, lit(L[i]) ? L[i] : RC.off, 0.4);
  }

  // Head seen from above: it gets shorter as it tilts, the face plate stays at the front.
  const hc = Math.cos(app.live.head * Math.PI / 180);
  const hb = -8, hf = hb + 36 * hc;
  ctx.fillStyle = vGrad(ctx, -18, 18, RC.shell, "#ffffff");
  roundRect(ctx, hb, -17, hf - hb, 34, 5); paint(ctx, ctx.fillStyle);
  roundRect(ctx, hf - 1, -15, 3, 30, 1); paint(ctx, RC.plate, 0.5);
  if (faceGlows()) { ctx.fillStyle = FACE_COLOR; ctx.fillRect(hf + 1, -9, 1, 18); }

  // Lift arms along both sides of the head, crossbar fork in front.
  const reach = -22 + LIFT_ARM * Math.cos(liftAngle());
  for (const y of [-21, 21]) {
    ctx.beginPath(); ctx.moveTo(-22, y); ctx.lineTo(reach, y);
    ctx.strokeStyle = RC.edge; ctx.lineWidth = 4.4; ctx.stroke();
    ctx.strokeStyle = "#dfe2e7"; ctx.lineWidth = 3; ctx.stroke();
    ctx.beginPath(); ctx.arc(-22, y, 2.6, 0, 2 * Math.PI); paint(ctx, RC.hub, 0.5);
  }
  roundRect(ctx, reach - 1, -23, 4, 46, 1.5); paint(ctx, "#d4d7dd", 0.7);
  for (const y of [-12, 9]) { roundRect(ctx, reach + 2.5, y, 3, 3, 0.8); paint(ctx, "#d4d7dd", 0.5); }
  ctx.restore();
}

function updateReadout() {
  $("r-head").textContent = `${app.live.head.toFixed(0)}°`;
  $("r-lift").textContent = `${app.live.lift.toFixed(0)} mm`;
  $("r-wheels").textContent = `${app.live.wheels[0].toFixed(0)} / ${app.live.wheels[1].toFixed(0)} mm/s`;
  const lr = $("r-lights");
  if (lr.children.length !== 5) lr.innerHTML = "<i></i><i></i><i></i><i></i><i></i>";
  app.live.lights.forEach((col, i) => { lr.children[i].style.background = col && col !== "#000000" ? col : ""; });
  const tl = app.timeline;
  if (app.session) {
    const s = Math.floor((app.session.past + app.t) / 1000);
    $("time").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} min`;
  } else $("time").textContent = `${(app.t / 1000).toFixed(2)} / ${tl ? (tl.duration_ms / 1000).toFixed(2) : "0.00"} s`;
  if (tl && document.activeElement !== $("scrub")) $("scrub").value = app.t;
  const cap = currentCaption();
  $("caption").innerHTML = cap ? "<span></span>" : "";
  if (cap) $("caption").firstChild.textContent = cap;
}

// ---------- Simulation loop ----------

function driveWheels() {
  const v = parseFloat($("drive-speed").value), d = app.manual.drive;
  let l = 0, r = 0;
  if (d.has("fwd")) { l += v; r += v; }
  if (d.has("back")) { l -= v; r -= v; }
  if (d.has("left")) { l -= v * 0.6; r += v * 0.6; }
  if (d.has("right")) { l += v * 0.6; r -= v * 0.6; }
  return [l, r];
}

function integratePose(dtMs) {
  const [l, r] = app.live.wheels, p = app.pose, dt = dtMs / 1000;
  if (!l && !r) return;
  const v = (l + r) / 2, w = (r - l) / TRACK_WIDTH;
  p.x += v * Math.cos(p.theta) * dt;
  p.y += v * Math.sin(p.theta) * dt;
  p.theta += w * dt;
  const last = p.trail[p.trail.length - 1];
  if (!last || Math.hypot(last[0] - p.x, last[1] - p.y) > 3) {
    p.trail.push([p.x, p.y]);
    if (p.trail.length > 3000) p.trail.shift();
  }
}

function approach(cur, target, maxStep) {
  return Math.abs(target - cur) <= maxStep ? target : cur + Math.sign(target - cur) * maxStep;
}

let lastPerf = performance.now();
function tick(now) {
  const dt = Math.min(100, now - lastPerf);
  lastPerf = now;
  if (app.busy) {
    // Hold still until the timeline with the input is there.
  } else if (app.playing && app.session) {
    const step = Math.min(dt * parseFloat($("rate").value), app.timeline.duration_ms - app.t);
    app.t += step;
    const f = frameAt(app.t);
    if (f) applyFrame(f);
    integratePose(step);
    correctPose();
    pumpLive();
  } else if (app.playing && app.timeline) {
    const rate = parseFloat($("rate").value);
    app.t += dt * rate;
    if (app.t >= app.timeline.duration_ms) {
      if ($("loop").checked) { app.t = 0; scheduleAudio(); } else { app.t = app.timeline.duration_ms; }
    }
    const f = frameAt(app.t);
    if (f) applyFrame(f);
    integratePose(dt * rate);
    if (app.t >= app.timeline.duration_ms && !$("loop").checked) pause();
  } else {
    // Manual control: move towards the slider targets at realistic speeds.
    app.live.head = approach(app.live.head, app.manual.head, 120 * dt / 1000);
    app.live.lift = approach(app.live.lift, app.manual.lift, 120 * dt / 1000);
    app.live.wheels = driveWheels();
    integratePose(dt);
  }
  app.live.posture = currentPosture();
  const up = app.live.posture === "held" || app.live.posture === "shaken";
  app.live.raise = approach(app.live.raise, up ? 14 : 0, 60 * dt / 1000);
  app.live.tilt = approach(app.live.tilt, app.live.posture === "on_back" ? 1 : 0, 2.5 * dt / 1000);
  drawDisplay();
  drawSide();
  drawFloor();
  updateReadout();
  updateInputs();
  requestAnimationFrame(tick);
}

// ---------- Controls ----------

function syncControls() {
  $("head").value = app.manual.head; $("head-val").textContent = `${(+app.manual.head).toFixed(0)}°`;
  $("lift").value = app.manual.lift; $("lift-val").textContent = `${(+app.manual.lift).toFixed(0)} mm`;
  $("speed-val").textContent = `${$("drive-speed").value} mm/s`;
}

function resetPose() { Object.assign(app.pose, { x: 0, y: 0, theta: Math.PI / 2, trail: [] }); }
function resetPoseIfFar() { if (Math.hypot(app.pose.x, app.pose.y) > 400) resetPose(); }

function takeManualControl() { if (app.playing) pause(); }

// Side/top views and readout: optional, so a phone keeps room for the list. Stored per device.
function setDetails(show, remember = true) {
  document.body.classList.toggle("no-details", !show);
  $("details").setAttribute("aria-pressed", String(show));
  if (remember) localStorage.setItem("sim.details", show ? "1" : "0");
}

function setupControls() {
  const stored = localStorage.getItem("sim.details");
  setDetails(stored === null ? !isMobile() : stored === "1", false);
  $("details").onclick = () => setDetails(document.body.classList.contains("no-details"));
  document.querySelectorAll("#tabs button").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#tabs button").forEach((x) => x.classList.toggle("active", x === b));
      app.tab = b.dataset.tab;
      renderList();
    };
  });
  $("search").oninput = renderList;
  $("play").onclick = () => { audioCtx(); app.playing ? pause() : play(); };
  $("replay").onclick = () => {
    audioCtx();
    // A live script or a sequence with inputs starts over without them.
    if (app.session || app.timeline && app.timeline.inputs.length) select(app.selected.kind, app.selected.id);
    else { seek(0); play(); }
  };
  $("scrub").oninput = () => seek(parseFloat($("scrub").value));
  $("rate").onchange = () => { if (app.playing) scheduleAudio(); };
  $("sound").onchange = () => { if (app.playing) scheduleAudio(); else stopAudio(); };
  $("head").oninput = () => { takeManualControl(); app.manual.head = parseFloat($("head").value); syncControls(); };
  $("lift").oninput = () => { takeManualControl(); app.manual.lift = parseFloat($("lift").value); syncControls(); };
  $("drive-speed").oninput = syncControls;
  $("lights").oninput = () => { takeManualControl(); app.live.lights = Array(5).fill($("lights").value); };
  $("lights-off").onclick = () => { app.live.lights = Array(5).fill("#000000"); $("lights").value = "#000000"; };
  $("reset-pose").onclick = resetPose;
  document.querySelectorAll(".pad button").forEach((b) => {
    const on = (e) => { e.preventDefault(); takeManualControl(); app.manual.drive.add(b.dataset.drive); b.classList.add("on"); };
    const off = () => { app.manual.drive.delete(b.dataset.drive); b.classList.remove("on"); };
    b.addEventListener("pointerdown", on);
    b.addEventListener("pointerup", off);
    b.addEventListener("pointerleave", off);
    b.addEventListener("pointercancel", off);
  });
  const keys = { w: "fwd", s: "back", a: "left", d: "right",
                 ArrowUp: "fwd", ArrowDown: "back", ArrowLeft: "left", ArrowRight: "right" };
  const typing = (e) => ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName) && e.target.type !== "range";
  document.addEventListener("keydown", (e) => {
    if (typing(e)) return;
    if (e.key === " ") { e.preventDefault(); audioCtx(); app.playing ? pause() : play(); return; }
    if (e.key === "v") { $("details").click(); return; }
    const k = keys[e.key];
    if (k && (app.tab === "control" || !e.key.startsWith("Arrow"))) {
      e.preventDefault(); takeManualControl(); app.manual.drive.add(k);
    }
  });
  document.addEventListener("keyup", (e) => { const k = keys[e.key]; if (k) app.manual.drive.delete(k); });
  syncControls();
}

async function init() {
  setupControls();
  requestAnimationFrame(tick);
  try {
    app.catalog = await getJSON("/api/catalog");
    const n = app.catalog;
    $("status").textContent = `${n.clips.length} Animationen · ${n.groups.length} Gruppen · ` +
      `${n.expressions.length + 1} Gesichter · ${n.sequences.length} Sequenzen · ${n.live.length} Live · Ton ${n.audio ? "an" : "nicht verfügbar"}`;
    if (!n.audio) $("sound").disabled = true;
    const neutral = decodeTimeline(await getJSON("/api/expression/Neutral"));
    app.idleFace = neutral.faces[neutral.frames[neutral.frames.length - 1][0]];
    renderList();
    const m = location.hash.match(/^#(live|clip|group|expression|sequence)\/(.+)$/);
    if (m) {
      const tab = { live: "live", clip: "clips", group: "groups", expression: "expressions", sequence: "sequences" }[m[1]];
      document.querySelector(`#tabs button[data-tab=${tab}]`).click();
      select(m[1], decodeURIComponent(m[2]), false);
    }
  } catch (e) {
    $("status").textContent = "Fehler beim Laden: " + e.message;
  }
}

init();
