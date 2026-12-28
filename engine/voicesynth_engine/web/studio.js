// The line studio: the Mac app's script editor, in the browser. Uses $, el, api, busy and say from index.html.
const TONES = ["normal", "thinking", "happy", "excited", "serious", "shout"];
const REASONS = { sentence: "end of sentence", ellipsis: "trailing off", clause: "clause break", comma: "comma", midPhrase: "split mid-phrase", paragraph: "new paragraph", explicit: "set in the script", toneChange: "tone change", end: "end of line" };
const uid = () => Math.random().toString(36).slice(2, 10);
const studio = { project: { lines: [], selected: "", maxWords: 32, onePerSentence: false, pronunciations: [] }, voices: [], whisper: false, loaded: false, busy: new Set(), dirty: false, saving: null };

const line = () => studio.project.lines.find(l => l.id === studio.project.selected);
const taken = s => s.takes.find(t => t.id === s.selected);
const current = (l, s) => { const t = taken(s); return !!t && t.voice === l.voice && t.text === s.text && t.tone === s.tone && t.direction === s.direction; };
const ready = l => l.segments.length && l.segments.every(s => current(l, s));
const playOnce = (() => { const player = new Audio(); return id => { player.src = "/api/files/" + id; player.play(); }; })();

function changed() {
  studio.dirty = true;
  clearTimeout(studio.saving);
  studio.saving = setTimeout(saveProject, 700);
}
async function saveProject() {
  clearTimeout(studio.saving);
  if (!studio.dirty) return;
  studio.dirty = false;
  try { await api("PUT", "/api/project", studio.project); } catch (e) { studio.dirty = true; say("Couldn't save the project: " + e.message, true); }
}
addEventListener("pagehide", saveProject);

function addLine() {
  const n = studio.project.lines.length + 1;
  const made = { id: uid(), name: `Line ${n}`, script: "", voice: line()?.voice || studio.voices[0]?.id || "", tone: "normal", segments: [] };
  studio.project.lines.push(made);
  studio.project.selected = made.id;
  changed(); renderStudio();
}

async function loadStudio(health) {
  studio.whisper = !!health.whisper;
  const saved = await api("GET", "/api/project");
  studio.project = { ...studio.project, ...saved };
  studio.loaded = true;
  if (!studio.project.lines.length) addLine();
  if (!line()) studio.project.selected = studio.project.lines[0].id;
  renderStudio();
}
function studioVoices(voices) {
  studio.voices = voices;
  const l = line();
  if (l && !l.voice) l.voice = voices[0]?.id || "";
  if (studio.loaded) renderStudio();
}

// -- the editor's toolbar ----------------------------------------------------

// execCommand keeps the browser's own undo working, which setting .value would not.
function replaceRange(start, end, text) {
  const box = $("script");
  box.focus(); box.setSelectionRange(start, end);
  if (!document.execCommand("insertText", false, text)) { box.setRangeText(text, start, end, "end"); box.dispatchEvent(new Event("input")); }
}
function insertTag(tag) {
  const { value, selectionStart: a, selectionEnd: b } = $("script");
  const before = a ? value[a - 1] : " ", after = value[b] || "";
  replaceRange(a, b, (/\s/.test(before) ? "" : " ") + tag + (after && /\s/.test(after) ? "" : " "));
}
function wrapTone(tone) {
  const { value, selectionStart: a, selectionEnd: b } = $("script");
  const open = `[tone:${tone}]`;
  replaceRange(a, b, open + value.slice(a, b) + "[/tone]");
  if (a === b) $("script").setSelectionRange(a + open.length, a + open.length);
}
function stammer() {
  const { value, selectionStart } = $("script");
  let a = selectionStart, b = selectionStart;
  while (a && /[\p{L}']/u.test(value[a - 1])) a--;
  while (b < value.length && /[\p{L}']/u.test(value[b])) b++;
  if (a < b) replaceRange(a, a, value.slice(a, b) + "... ");
}

// -- splitting and generating ------------------------------------------------

async function plan(l) {
  const d = await api("POST", "/api/plan", { script: l.script, tone: l.tone, settings: { max_words: Number(studio.project.maxWords) || 32, one_per_sentence: studio.project.onePerSentence } });
  return d;
}
// Keep takes, directions and hand-set pauses for every segment whose words and tone didn't change.
function applyPlan(l, segments) {
  const old = [...l.segments];
  l.segments = segments.map(p => {
    const i = old.findIndex(s => s.text === p.text && s.tone === p.tone);
    if (i < 0) return { id: uid(), text: p.text, tone: p.tone, direction: "", pause: p.pause_after_ms, planned: p.pause_after_ms, reason: p.reason, takes: [], selected: "" };
    const [kept] = old.splice(i, 1);
    if (!(kept.pause !== kept.planned && kept.planned === p.pause_after_ms)) kept.pause = p.pause_after_ms;
    return Object.assign(kept, { planned: p.pause_after_ms, reason: p.reason });
  });
}
async function breakDown() {
  const l = line();
  const d = await plan(l);
  applyPlan(l, d.segments);
  changed(); renderStudio();
  if (!d.segments.length) throw new Error("There are no words to speak yet.");
}

// One new take. With word checking on, wrong words earn another try with a new seed.
async function generateSegment(l, s) {
  if (studio.busy.has(s.id)) return;
  studio.busy.add(s.id); renderSegments();
  try {
    const check = $("checkWords").checked && studio.whisper;
    const spoken = { voice: l.voice, text: s.text, tone: s.tone, direction: s.direction };
    let best = null;
    for (let attempt = 0; attempt < (check ? 3 : 1); attempt++) {
      const seed = 1 + Math.floor(Math.random() * 999999);
      const d = await api("POST", "/api/generate", { ...spoken, seed, best_of: 4, check });
      const take = { id: uid(), file: d.file, duration: d.duration, seed, ...spoken, heard: d.heard, error: d.error_rate };
      if (!best || (take.error || 0) < (best.error ?? 1)) best = take;
      if ((best.error || 0) <= 0.05) break;
    }
    s.takes.push(best); s.selected = best.id; changed();
  } finally {
    studio.busy.delete(s.id); renderStudio();
  }
}
async function generateLine(l) {
  if (!l.segments.length) await breakDown();
  for (const s of l.segments.filter(s => !current(l, s))) await generateSegment(l, s);
}

const parts = l => l.segments.map(s => ({ file: taken(s).file, pause_after_ms: s.pause, text: s.text }));
async function playLine() {
  const l = line();
  if (!ready(l)) throw new Error("Generate every segment first.");
  const d = await api("POST", "/api/export", { preview: true, segments: parts(l) });
  playOnce(d.file);
}
async function exportLine(l, format, lips) {
  if (!ready(l)) throw new Error(`Generate every segment of ${l.name} first.`);
  return api("POST", "/api/export", { name: l.name, segments: parts(l), format, lips });
}
async function showExport(made) {
  const files = [{ id: made.file, name: made.name + ".wav" }, ...(made.lips?.files || []).filter(f => !f.name.endsWith(".wav"))];
  const holder = el("div", { style: "display:grid;gap:10px" });
  $("exported").prepend(el("div", { className: "card" }, el("b", { textContent: made.name }),
    el("div", { className: "muted", textContent: "Saved: " + made.path }),
    el("div", { className: "error", textContent: made.lips?.error ? "No lip files: " + made.lips.error : "" }),
    el("div", { className: "muted", textContent: made.lips?.files.length ? "Lip files: " + made.lips.files.map(f => f.name).join(", ") : "" }),
    el("audio", { controls: true, src: "/api/files/" + files[0].id }), holder));
  const fuz = files.find(f => f.name.endsWith(".fuz"));
  if (fuz) await preview(holder, { upload: fuz.id }, "Sync check");
}

// -- drawing -----------------------------------------------------------------

const option = (value, textContent = value) => el("option", { value, textContent });
const action = (textContent, run, message = "", props = {}) => {
  const b = el("button", { type: "button", textContent, ...props });
  b.onclick = () => busy(b, message, run);
  return b;
};

function renderStudio() {
  const l = line();
  if (!l) return;
  $("lines").replaceChildren(...studio.project.lines.map(x => {
    const b = el("button", { type: "button", className: "tile" + (x.id === l.id ? " on" : "") }, el("span", { textContent: (ready(x) ? "✓ " : "") + x.name }));
    b.onclick = () => { studio.project.selected = x.id; changed(); renderStudio(); };
    return b;
  }));
  $("lineName").value = l.name;
  const known = studio.voices.some(v => v.id === l.voice);
  $("lineVoice").replaceChildren(...studio.voices.map(v => option(v.id, v.name + (v.cloned ? ` (${v.engine === "caramel" ? "Caramel, experimental" : "VoxCPM2"})` : ""))), ...(known || !l.voice ? [] : [option(l.voice, l.voice + " (missing)")]));
  $("lineVoice").value = l.voice;
  $("lineTone").value = l.tone;
  if ($("script").value !== l.script) $("script").value = l.script;
  renderSegments();
}

function renderSegments() {
  const l = line();
  if (!l) return;
  const rows = [];
  l.segments.forEach((s, i) => {
    const text = el("textarea", { rows: 2, value: s.text, ariaLabel: "Spoken text" });
    text.onchange = () => { s.text = text.value; changed(); renderStudio(); };
    const tone = el("select", { ariaLabel: "Tone" }, ...TONES.map(t => option(t)));
    tone.value = s.tone; tone.onchange = () => { s.tone = tone.value; changed(); renderStudio(); };
    const words = s.text.replace(/<p:\d+>/g, " ").split(/[\s-]+/).filter(w => /[\p{L}\p{N}]/u.test(w)).length;
    const controls = [el("span", { className: words > studio.project.maxWords ? "error" : "muted", textContent: `${words} / ${studio.project.maxWords} words` }), tone];
    if (l.voice.startsWith("voxcpm2:")) {
      const direction = el("input", { className: "grow", value: s.direction, placeholder: "Direction, e.g. weary, half whispering" });
      direction.onchange = () => { s.direction = direction.value; changed(); renderStudio(); };
      controls.push(direction);
    }
    controls.push(el("span", { className: "grow" }));
    if (s.takes.length > 1) {
      const takes = el("select", { ariaLabel: "Take" }, ...s.takes.map((t, n) => option(t.id, `Take ${n + 1}`)));
      takes.value = s.selected; takes.onchange = () => { s.selected = takes.value; changed(); renderStudio(); };
      controls.push(takes);
    }
    const take = taken(s);
    if (take) controls.push(el("span", { className: "muted", textContent: (current(l, s) ? "" : "Out of date · ") + take.duration.toFixed(1) + " s" }), action("Play", async () => playOnce(take.file)));
    controls.push(studio.busy.has(s.id) ? el("span", { className: "muted", textContent: "Generating…" }) : action(take ? "New take" : "Generate", () => generateSegment(l, s), "Generating… the first time loads the model."));
    controls.push(action("Merge next", async () => {
      const [next] = l.segments.splice(i + 1, 1);
      Object.assign(s, { text: s.text + " " + next.text, pause: next.pause, planned: next.planned, reason: next.reason });
      changed(); renderStudio();
    }, "", { disabled: i === l.segments.length - 1 }), action("Delete", async () => { l.segments.splice(i, 1); changed(); renderStudio(); }));
    rows.push(el("div", { className: "card" }, text, el("div", { className: "row" }, ...controls),
      el("div", { className: "muted", textContent: take && take.error > 0.05 ? "The checker heard: " + take.heard : "" })));
    if (i < l.segments.length - 1) {
      const slider = el("input", { type: "range", min: 0, max: 2000, step: 10, value: s.pause, ariaLabel: "Pause after this segment" });
      const value = el("span", { textContent: s.pause + " ms" });
      slider.oninput = () => { s.pause = Number(slider.value); value.textContent = s.pause + " ms"; changed(); };
      slider.onchange = () => renderSegments();
      rows.push(el("div", { className: "row pause" }, el("span", { className: "muted", textContent: "Pause" }), slider, value,
        s.pause !== s.planned ? action("Reset", async () => { s.pause = s.planned; changed(); renderSegments(); }) : el("span", { className: "muted", textContent: REASONS[s.reason] || "" })));
    }
  });
  $("segments").replaceChildren(...rows);
}

let checking;
$("script").oninput = () => {
  const l = line(); l.script = $("script").value; changed();
  clearTimeout(checking);
  checking = setTimeout(async () => { try { $("issues").textContent = (await plan(l)).issues.join("  "); } catch { /* shown when broken down */ } }, 500);
};
$("lineName").onchange = () => { line().name = $("lineName").value.trim() || "Line"; changed(); renderStudio(); };
$("lineVoice").onchange = () => { line().voice = $("lineVoice").value; changed(); renderStudio(); };
$("lineTone").replaceChildren(...TONES.map(t => option(t)));
$("lineTone").onchange = () => { line().tone = $("lineTone").value; changed(); };
$("wrapTone").replaceChildren(option("", "Tone for selection…"), ...TONES.map(t => option(t)));
$("wrapTone").onchange = () => { if ($("wrapTone").value) wrapTone($("wrapTone").value); $("wrapTone").value = ""; };
document.querySelectorAll("[data-insert]").forEach(b => b.onclick = () => insertTag(b.dataset.insert));
$("exactPause").onclick = () => insertTag(`[pause ${Math.min(Math.max(Math.round(Number($("pauseMs").value) || 0), 0), 10000)}]`);
$("stammer").onclick = stammer;
$("addLine").onclick = addLine;
$("deleteLine").onclick = () => {
  if (!confirm(`Delete ${line().name}? Exported files are kept.`)) return;
  studio.project.lines = studio.project.lines.filter(x => x.id !== studio.project.selected);
  studio.project.selected = studio.project.lines[0]?.id || "";
  changed();
  if (studio.project.lines.length) renderStudio(); else addLine();
};
$("maxWords").onchange = () => { studio.project.maxWords = Math.min(Math.max(Number($("maxWords").value) || 32, 4), 60); changed(); renderSegments(); };
$("onePerSentence").onchange = () => { studio.project.onePerSentence = $("onePerSentence").checked; changed(); };
$("pronunciations").onchange = () => {
  studio.project.pronunciations = $("pronunciations").value.split("\n").map(r => r.split("=")).filter(p => p.length === 2 && p[0].trim())
    .map(([written, spoken]) => ({ written: written.trim(), spoken: spoken.trim() }));
  changed();
};
$("breakDown").onclick = () => busy($("breakDown"), "Splitting…", breakDown);
$("generateLine").onclick = () => busy($("generateLine"), "Generating… the first time loads the model.", () => generateLine(line()));
$("playLine").onclick = () => busy($("playLine"), "Joining…", playLine);
for (const [id, format, lips] of [["saveGame", "game", false], ["saveMaster", "master", false], ["saveLips", "game", true]])
  $(id).onclick = () => busy($(id), lips ? "Saving the line and making its lip files…" : "Saving…", async () => showExport(await exportLine(line(), format, lips)));
$("saveAll").onclick = () => busy($("saveAll"), "Saving every finished line with lip files…", async () => {
  const done = studio.project.lines.filter(ready);
  if (!done.length) throw new Error("No line is finished yet.");
  const names = new Set();
  for (const l of done) {
    let name = l.name, n = 2;
    while (names.has(name.toLowerCase())) name = `${l.name}_${n++}`;
    names.add(name.toLowerCase());
    await showExport(await api("POST", "/api/export", { name, segments: parts(l), format: "game", lips: true }));
  }
});
function showProjectSettings() {
  $("maxWords").value = studio.project.maxWords;
  $("onePerSentence").checked = studio.project.onePerSentence;
  $("pronunciations").value = studio.project.pronunciations.map(p => `${p.written} = ${p.spoken}`).join("\n");
}
