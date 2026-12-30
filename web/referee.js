import { api, app, attempt, camera, cameraName, clock, eventText, field, h, openDialog, options, sideName, toast } from "./lib.js";

const STATES = {
  setup: "Setting up", ready: "Ready, waiting for Go", live: "Match is on", paused: "Stopped",
};
const CALLS = ["warning", "foul"];
const SEEN = ["elbow", "shoulder", "false_start", "peg", "slip"];

// Remembered in this browser.
const detecting = () => app.canDetect && localStorage.getItem("detect") !== "off";

let root, ui, viewing, thumbTimer, dragging = false;

export function open(element) {
  root = element;
  document.addEventListener("keydown", shortcut);
  draw();
}

export function close() {
  document.removeEventListener("keydown", shortcut);
  stopVideo();
  ui = null;
}

function stopVideo() {
  clearInterval(thumbTimer);
  // An image stream keeps its connection until its address is cleared.
  if (ui?.screen) ui.screen.src = "";
}

function draw() {
  stopVideo();
  ui = null;
  if (app.match) drawMatch();
  else drawSetup();
}

// ---- new match ----

function drawSetup() {
  const on = app.cameras.filter((c) => c.enabled);
  if (!on.length) {
    root.replaceChildren(h("section.setup.stack", {},
      h("h1", {}, "Add a camera or a video first"),
      h("p", {}, "The match needs a picture. A video file works just like a camera, so you can try everything without a table."),
      h("div", {}, h("button.main", { onclick: () => (location.hash = "cameras") }, "Go to cameras"))));
    return;
  }
  const main = h("select", { name: "main" }, options(on.map((c) => [String(c.id), c.name])));
  const extra = h("div");
  const go = h("select", { name: "go" });
  const goField = field("Go", go);

  const cameraPicked = () => {
    const chosen = camera(Number(main.value));
    const others = on.filter((c) => c !== chosen && (c.kind === "file") === (chosen.kind === "file"));
    extra.replaceChildren(...(others.length ? [h("span", {}, "Other angles of this match"), ...others.map((c) =>
      h("label.tick", {}, h("input", { type: "checkbox", name: "extra", value: c.id, checked: c.kind !== "file" }), c.name))] : []));
    goField.hidden = !chosen.go_marks.length;
    go.replaceChildren(...options([["", "I press Go"], ...chosen.go_marks.map((t) => [String(t), `Automatic at ${clock(t)}`])]));
  };
  main.onchange = cameraPicked;
  cameraPicked();

  const form = h("form.setup.stack", {
    onsubmit: (event) => {
      event.preventDefault();
      const data = new FormData(form);
      attempt(async () => {
        const match = await api("/matches", {
          left_name: data.get("left"), right_name: data.get("right"), arm: data.get("arm"),
          table_name: data.get("table"), scoreboard_id: data.get("scoreboard"),
          camera_ids: [Number(main.value), ...data.getAll("extra").map(Number)],
          auto_go_t: go.value && !goField.hidden ? Number(go.value) : null,
        });
        await api(`/matches/${match.id}/setup`, null, "POST");
      });
    },
  },
  h("h1", {}, "New match"),
  h("div.corners", {},
    field("On the left of the picture", h("input", { name: "left", required: true, maxLength: 100, autocomplete: "off" })),
    field("On the right of the picture", h("input", { name: "right", required: true, maxLength: 100, autocomplete: "off" }))),
  h("div.grid3", {},
    field("Arm", h("select", { name: "arm" }, options([["right", "Right arm"], ["left", "Left arm"]]))),
    field("Table (optional)", h("input", { name: "table", maxLength: 50 })),
    field("Scoreboard ID (optional)", h("input", { name: "scoreboard", maxLength: 100 }))),
  h("div.grid3", {}, field("Main camera", main), goField, extra),
  h("div", {}, h("button.main", {}, "Open match")));
  root.replaceChildren(form);
}

// ---- match ----

const act = (action) => attempt(() => api(`/matches/${app.match.id}/${action}`, null, "POST"));
const mark = (type, side) => attempt(async () => {
  await api(`/matches/${app.match.id}/events`, { type, side });
  toast(`${app.types[type]} marked`);
});
const control = (action, value) => attempt(() => api("/transport", { action, value }));

function pad(side) {
  const button = (type) => h("button", { onclick: () => mark(type, side) }, app.types[type]);
  const tally = h("div.tally");
  const pin = h("button.pin", { onclick: () => mark("pin", side) }, "Wins by pin");
  const marks = [...CALLS, ...SEEN].map(button);
  return {
    pin, marks, tally,
    node: h(`section.pad.${side}`, {}, h("h2", {}, sideName(app.match, side)), tally, pin,
      ...marks.slice(0, CALLS.length), h("hr"), ...marks.slice(CALLS.length)),
  };
}

function drawMatch() {
  const match = app.match;
  if (!match.camera_ids.includes(viewing)) viewing = match.camera_ids[0];
  const left = pad("left"), right = pad("right");
  ui = {
    id: match.id, left, right,
    state: h("span.state"), time: h("span.time"),
    screen: h("img", { alt: "Camera picture" }), lost: h("div.lost", { hidden: true }),
    ready: h("button", { onclick: () => act("ready") }, "Ready", h("kbd", {}, "R")),
    go: h("button.go", { onclick: () => act("go") }, "Go", h("kbd", {}, "G")),
    stop: h("button.stop", { onclick: () => act("stop") }, "Stop", h("kbd", {}, "S")),
    missed: h("button", { onclick: missedEvent }, "Missed event"),
    finish: h("button", { onclick: finishMatch }, "Finish match"),
    events: h("ul.events"), thumbs: h("div.thumbs"),
    recording: h("p.quiet"),
    detect: app.canDetect && h("button", {
      title: "Shows the arms and grip that the app finds. The picture is less smooth on a slow computer",
      onclick: () => { localStorage.setItem("detect", detecting() ? "off" : "on"); showCamera(viewing); },
    }, "Show detection"),
  };
  const play = match.mode === "file" ? drawPlayback() : null;
  root.replaceChildren(h("div.match", {}, left.node,
    h("div.centre", {},
      h("div.banner", {}, ui.state, ui.time),
      h("div.screen", {}, ui.screen, ui.lost),
      play,
      ui.thumbs,
      h("div.calls", {}, ui.ready, ui.go, ui.stop),
      h("div.row", {}, ui.missed, ui.finish, ui.detect, ui.recording),
      ui.events),
    right.node));
  showCamera(viewing);
  update();
}

function drawPlayback() {
  ui.play = h("button", { onclick: togglePlay }, "Play");
  ui.slider = h("input", {
    type: "range", min: 0, max: 1, step: 0.001, "aria-label": "Video position",
    onpointerdown: () => (dragging = true),
    onchange: () => { dragging = false; control("seek", Number(ui.slider.value)); ui.slider.blur(); },
  });
  ui.ticks = h("div");
  ui.rate = h("select", { "aria-label": "Speed", onchange: () => { control("rate", Number(ui.rate.value)); ui.rate.blur(); } },
    options([["1", "Full speed"], ["0.5", "Half speed"], ["0.25", "Quarter speed"], ["0.1", "Tenth speed"]], "1"));
  return h("div.play", {},
    h("div.row", {}, ui.play,
      h("button", { onclick: () => control("step", -1), "aria-label": "Back one frame", title: "Back one frame (left arrow)" }, "−1"),
      h("button", { onclick: () => control("step", 1), "aria-label": "Forward one frame", title: "Forward one frame (right arrow)" }, "+1"),
      h("button", { onclick: () => control("restart") }, "Restart")),
    h("div.seek", {}, ui.slider, ui.ticks), ui.rate);
}

const togglePlay = () => control(app.tick?.transport.playing ? "pause" : "play");

function showCamera(id) {
  viewing = id;
  ui.screen.src = `/api/cameras/${id}/stream?detect=${detecting()}&${Date.now()}`;
  if (ui.detect) ui.detect.setAttribute("aria-pressed", detecting());
  clearInterval(thumbTimer);
  const others = app.match.camera_ids.filter((c) => c !== id);
  const images = others.map((c) => [c, h("img", { alt: "" })]);
  ui.thumbs.replaceChildren(...images.map(([c, img]) => h("button", { onclick: () => showCamera(c) }, img, cameraName(c))));
  ui.thumbs.hidden = !others.length;
  const refresh = () => images.forEach(([c, img]) => (img.src = `/api/cameras/${c}/frame.jpg?width=320&${Date.now()}`));
  refresh();
  if (others.length) thumbTimer = setInterval(refresh, 1000);
  camerasChanged();
}

function tallyNodes({ warnings, fouls, lost_on_fouls }) {
  if (lost_on_fouls) return [h("strong", {}, `${fouls} fouls`), "Loses under the two-foul rule"];
  if (!warnings && !fouls) return ["No warnings or fouls"];
  return [h("strong", {}, `${fouls} ${fouls === 1 ? "foul" : "fouls"}, ${warnings} ${warnings === 1 ? "warning" : "warnings"}`)];
}

function update() {
  const match = app.match, state = match.state;
  ui.state.textContent = STATES[state];
  ui.ready.disabled = !["setup", "paused"].includes(state);
  ui.go.disabled = state !== "ready";
  ui.stop.disabled = !["ready", "live"].includes(state);
  ui.missed.disabled = state === "setup";
  for (const side of ["left", "right"]) {
    ui[side].tally.replaceChildren(...tallyNodes(match.tally[side]));
    ui[side].marks.forEach((b) => (b.disabled = state === "setup"));
    ui[side].pin.disabled = !["live", "paused"].includes(state) || match.go_t === null;
  }
  ui.events.replaceChildren(...[...match.events].reverse().map((event) => {
    const wrong = event.label.verdict === "wrong";
    const clip = event.clips.find((c) => c.camera_id === viewing) ?? event.clips[0];
    const hidden = event.visibility !== null && event.visibility < 0.5;
    const source = event.source === "detector" ? `Alert, ${hidden ? "cannot judge" : Math.round(event.confidence * 100) + "% sure"}`
      : event.source === "missed" ? "Missed event" : "";
    return h(wrong ? "li.gone" : "li", {},
      h("span.time", {}, clock(event.label.t)),
      h("span", {}, h(`span.dot.${event.label.side ?? "none"}`), eventText(match, event), " ", h("span.quiet", {}, source)),
      clip && h("button", { disabled: clip.status !== "ready", onclick: () => replay(event) },
        { pending: "Saving clip", ready: "Replay", failed: "No clip" }[clip.status]),
      h("button.plain", { onclick: () => attempt(() => api(`/events/${event.id}/review`, { verdict: wrong ? "correct" : "wrong" })) }, wrong ? "Restore" : "Undo"));
  }));
  if (ui.ticks) drawTicks();
}

function drawTicks() {
  const duration = app.tick?.transport.duration;
  if (!duration) return;
  const at = (t, kind, title) => {
    const node = h(kind ? `i.${kind}` : "i", { title });
    node.style.left = `${(t / duration) * 100}%`;
    return node;
  };
  ui.ticks.replaceChildren(
    ...(camera(app.match.camera_ids[0])?.go_marks ?? []).map((t) => at(t, "go", `Go at ${clock(t)}`)),
    ...app.match.events.filter((e) => e.label.verdict !== "wrong").map((e) => at(e.label.t, "", eventText(app.match, e))));
}

function replay(event) {
  const video = h("video", { controls: true, autoplay: true, muted: true, loop: true });
  const load = (clip) => { video.src = `/api/clips/${clip.id}/video`; video.playbackRate = Number(speed.value); };
  const speed = h("select", { "aria-label": "Speed", onchange: () => (video.playbackRate = Number(speed.value)) },
    options([["1", "Full speed"], ["0.5", "Half speed"], ["0.25", "Quarter speed"], ["0.1", "Tenth speed"]], "0.25"));
  video.onloadedmetadata = () => (video.playbackRate = Number(speed.value));
  const ready = event.clips.filter((c) => c.status === "ready");
  const dialog = openDialog(h("dialog.wide.stack", {}, h("h2", {}, eventText(app.match, event)),
    h("div.screen", {}, video),
    h("div.row", {}, h("div", {}, speed),
      ready.length > 1 && ready.map((c) => h("button", { onclick: () => load(c) }, cameraName(c.camera_id))),
      h("button.main", { onclick: () => dialog.close() }, "Close"))));
  load(ready.find((c) => c.camera_id === viewing) ?? ready[0]);
}

function missedEvent() {
  const match = app.match;
  const t = app.tick?.clock?.now; // the moment the button was pressed
  const type = h("select", {}, options(Object.entries(app.types).filter(([k]) => k !== "test")));
  const dialog = openDialog(h("dialog.stack", {},
    h("h2", {}, `Missed event at ${clock(t)}`),
    field("What happened", type),
    h("p", {}, "Who? For a pin, choose the winner."),
    h("div.choice", {}, ["left", "right"].map((side) => h("button", {
      onclick: () => attempt(async () => {
        await api(`/matches/${match.id}/missed-event`, { type: type.value, side, t });
        dialog.close();
        toast("Missed event saved");
      }),
    }, h(`span.dot.${side}`), sideName(match, side)))),
    h("div", {}, h("button", { onclick: () => dialog.close() }, "Cancel"))));
}

function finishMatch() {
  const match = app.match;
  const pin = match.events.findLast((e) => e.label.type === "pin" && e.label.verdict === "correct");
  let winner = pin?.label.side ?? null, reason = "pin";
  if (!winner) {
    for (const [side, other] of [["left", "right"], ["right", "left"]]) {
      if (match.tally[side].lost_on_fouls) [winner, reason] = [other, "fouls"];
    }
  }
  const choices = [["left", sideName(match, "left")], ["right", sideName(match, "right")], ["none", "No result"]];
  const why = h("select", {}, options([["pin", "Pin"], ["fouls", "Fouls"], ["forfeit", "Forfeit"]], reason));
  const whyField = field("Won by", why);
  const save = h("button.main", {
    onclick: () => attempt(async () => {
      await api(`/matches/${match.id}/finish`, winner === "none" ? { winner: null, reason: "no_result" } : { winner, reason: why.value });
      dialog.close();
      toast("Match finished");
      location.hash = `review/${match.id}`;
    }),
  }, "Finish match");
  const buttons = choices.map(([value, text]) => h("button", { onclick: () => { winner = value; refresh(); } },
    value !== "none" && h(`span.dot.${value}`), text));
  const refresh = () => {
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", choices[i][0] === winner));
    whyField.hidden = winner === "none";
    save.disabled = winner === null;
  };
  refresh();
  const dialog = openDialog(h("dialog.stack", {}, h("h2", {}, "Who won?"),
    h("div.choice", {}, buttons), whyField,
    h("div.row", {}, save, h("button", { onclick: () => dialog.close() }, "Keep going"))));
}

function shortcut(event) {
  if (!ui || event.ctrlKey || event.metaKey || event.altKey || event.repeat && event.key.length === 1) return;
  if (document.querySelector("dialog[open]") || event.target.closest("input, select, textarea")) return;
  const key = event.key.toLowerCase();
  const button = { r: ui.ready, g: ui.go, s: ui.stop }[key];
  if (button) button.click();
  else if (ui.play && key === " ") togglePlay();
  else if (ui.play && key === "arrowleft") control("step", -1);
  else if (ui.play && key === "arrowright") control("step", 1);
  else return;
  event.preventDefault();
}

export function matchChanged(match) {
  if (match.id === ui?.id && app.match) update();
  else if (Boolean(app.match) !== Boolean(ui)) draw();
}

export function camerasChanged() {
  if (!ui) {
    // Keep a half-filled form.
    if (!app.match && !root.querySelector("form")) draw();
    return;
  }
  const now = camera(viewing);
  ui.lost.hidden = now?.status !== "lost";
  ui.lost.textContent = `${now?.name}: ${now?.message}. Trying again. The match continues`;
  if (ui.ticks) drawTicks();
}

export function tick({ transport, clock: time }) {
  if (!ui || !time) return;
  const sinceGo = time.go_t !== null && ["live", "paused"].includes(time.state);
  ui.time.textContent = time.state === "live" && sinceGo ? `${clock(time.now - time.go_t)} since Go` : clock(time.now);
  if (ui.slider) {
    if (Number(ui.slider.max) !== transport.duration) { ui.slider.max = transport.duration; drawTicks(); }
    if (!dragging) ui.slider.value = transport.pos;
    ui.play.textContent = transport.playing ? "Pause" : "Play";
    if (document.activeElement !== ui.rate) ui.rate.value = String(transport.rate);
  }
  const recorders = Object.entries(time.recording);
  const failed = recorders.find(([, r]) => r.failed);
  const dropped = recorders.reduce((n, [, r]) => n + r.dropped, 0);
  ui.recording.className = failed || dropped ? "warn" : "quiet";
  ui.recording.textContent = failed ? `Recording stopped: ${failed[1].failed}`
    : dropped ? `Recording, ${dropped} frames lost` : recorders.length ? "Recording" : "";
}
