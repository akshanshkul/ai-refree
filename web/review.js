import { api, app, attempt, cameraName, clock, eventText, field, h, options, reviewer, sideName, toast } from "./lib.js";

let root, matches, match, eventId, ui;
const RESULT = { pin: "by pin", fouls: "on fouls", forfeit: "by forfeit" };

export async function open(element, matchId) {
  root = element;
  match = null;
  ui = null;
  eventId = null;
  matches = (await attempt(() => api("/matches"))) ?? [];
  matches = matches.filter((m) => m.state !== "idle");
  if (!matches.length) {
    root.replaceChildren(h("section.setup.stack", {}, h("h1", {}, "No matches yet"),
      h("p", {}, "Run a match on the Referee page. Its clips will be here to check."),
      h("div", {}, h("button.main", { onclick: () => (location.hash = "referee") }, "Go to referee"))));
    return;
  }
  await select(Number(matchId) || matches[0].id);
}

export function close() { ui = null; }

async function select(id) {
  match = await attempt(() => api(`/matches/${id}`));
  if (!match) return;
  const first = match.events.find((e) => !e.label.reviewed) ?? match.events[0];
  eventId = first?.id ?? null;
  draw();
}

function result(m) {
  if (m.winner) return `${sideName(m, m.winner)} won ${RESULT[m.reason] ?? ""}`;
  return { interrupted: "Interrupted", no_result: "No result" }[m.reason] ?? "In progress";
}

function draw() {
  const list = h("div.list", {}, matches.map((m) => h("button", {
    "aria-pressed": m.id === match.id, onclick: () => select(m.id),
  }, `${m.left_name} and ${m.right_name}`, h("small", {}, `${result(m)}. ${m.event_count} ${m.event_count === 1 ? "event" : "events"}`))));
  const canRepeat = match.mode === "file" && match.go_t !== null && match.state === "finished";
  ui = { events: h("ul.events"), stage: h("div") };
  root.replaceChildren(h("div.review", {}, list, h("div.stack", {},
    h("div.row", {}, h("h1", {}, `${match.left_name} and ${match.right_name}`), h("span.quiet", {}, result(match)),
      canRepeat && h("button", {
        title: "Opens a new match on the same video, with Go at the same moment",
        onclick: () => attempt(async () => { await api(`/matches/${match.id}/repeat`, null, "POST"); location.hash = "referee"; }),
      }, "Run this video again")),
    ui.stage, ui.events)));
  drawEvents();
  drawStage();
}

function drawEvents() {
  const full = match.recordings.some((r) => r.status === "ready");
  ui.events.replaceChildren(
    ...match.events.map((e) => h(e.label.verdict === "wrong" ? "li.gone" : "li", {},
      h("span.time", {}, clock(e.label.t)),
      h("span", {}, h(`span.dot.${e.label.side ?? "none"}`), eventText(match, e)),
      h("span.quiet", {}, e.label.reviewed ? { correct: "Checked", wrong: "Wrong", unclear: "Unclear" }[e.label.verdict] : "Not checked"),
      h("button", { "aria-pressed": e.id === eventId, onclick: () => pick(e.id) }, "Check"))),
    h("li", {}, h("span.time", {}, clock(0)), h("span", {}, "Full recording"),
      h("button", { "aria-pressed": eventId === null, disabled: !full, onclick: () => pick(null) }, "Watch")));
}

function pick(id) {
  eventId = id;
  drawEvents();
  drawStage();
}

const FRAME = 1 / 30;

function player(sources, startOf, jumpTo) {
  const video = h("video", { controls: true, muted: true });
  let current = null;
  const speed = h("select", { "aria-label": "Speed", onchange: () => (video.playbackRate = Number(speed.value)) },
    options([["1", "Full speed"], ["0.5", "Half speed"], ["0.25", "Quarter speed"], ["0.1", "Tenth speed"]], "0.5"));
  const time = h("span.time");
  const showTime = () => (time.textContent = clock(api.time()));
  const lost = h("div.lost", { hidden: true }, "This browser cannot play this video format");
  const buttons = sources.length > 1 ? sources.map((s) => h("button", { onclick: () => load(s) }, cameraName(s.camera_id))) : [];
  function load(source) {
    // Changing camera keeps the same moment of the match.
    const at = current ? api.time() : jumpTo;
    current = source;
    lost.hidden = true;
    video.src = startOf(source);
    video.onloadedmetadata = () => {
      video.playbackRate = Number(speed.value);
      video.currentTime = Math.max(0, at - source.start_t);
    };
    buttons.forEach((b, i) => b.setAttribute("aria-pressed", sources[i] === source));
  }
  video.onerror = () => (lost.hidden = false);
  video.ontimeupdate = video.onseeked = showTime;
  const step = (n) => { video.pause(); video.currentTime += n * FRAME; };
  const api = {
    time: () => current.start_t + video.currentTime,
    jump: (t) => { video.pause(); video.currentTime = Math.max(0, t - current.start_t); },
    node: h("div.stack", {}, h("div.screen", {}, video, lost),
      h("div.row", {},
        h("button", { onclick: () => step(-1), "aria-label": "Back one frame" }, "−1"),
        h("button", { onclick: () => step(1), "aria-label": "Forward one frame" }, "+1"),
        h("div", {}, speed), time, buttons)),
  };
  load(sources[0]);
  return api;
}

const typePairs = () => Object.entries(app.types).filter(([key]) => key !== "test");
const sidePairs = () => [["left", match.left_name], ["right", match.right_name]];

function drawStage() {
  const event = match.events.find((e) => e.id === eventId);
  ui.waiting = false;
  if (!event) return drawRecording();
  const clips = event.clips.filter((c) => c.status === "ready");
  if (!clips.length) {
    ui.waiting = event.clips.some((c) => c.status === "pending");
    ui.stage.replaceChildren(h("p", {}, ui.waiting ? "Saving the clip" : "There is no video for this event."));
    return;
  }
  const view = player(clips, (c) => `/api/clips/${c.id}/video`, event.label.t);
  let exact = event.label.t;
  const moment = h("span.time", {}, clock(exact));
  const type = h("select", {}, options(typePairs(), event.label.type));
  const side = h("select", {}, options([["", "Not set"], ...sidePairs()], event.label.side ?? ""));
  const note = h("textarea", { rows: 2, value: event.label.note, maxLength: 2000 });
  const name = h("input", { value: reviewer.get(), maxLength: 100, onchange: () => reviewer.set(name.value) });
  const judge = (verdict) => attempt(async () => {
    match = await api(`/events/${event.id}/review`, {
      verdict, note: note.value, reviewer: name.value,
      corrected_type: type.value, corrected_side: side.value || null, corrected_t: exact,
    });
    toast("Review saved");
    const next = match.events.find((e) => !e.label.reviewed);
    pick(next ? next.id : event.id);
  });
  const isTest = event.type === "test";
  ui.stage.replaceChildren(h("div.judge", {}, view.node, h("div.stack", {},
    h("h2", {}, eventText(match, event)),
    isTest ? h("p", {}, "This is a test alert from the dummy detector. It is never exported as a label.") : [
      field("What happened", type),
      field("Who (winner, for a pin)", side),
      h("div.stack", {}, h("div", {}, "Exact moment ", moment),
        h("div.row", {}, h("button", { onclick: () => { exact = view.time(); moment.textContent = clock(exact); } }, "Use this frame"),
          h("button", { onclick: () => view.jump(exact) }, "Show it"))),
      field("Note", note), field("Your name", name)],
    h("div.row", {},
      h("button.main", { onclick: () => judge("correct") }, "Correct"),
      h("button", { onclick: () => judge("wrong") }, "Did not happen"),
      h("button", { onclick: () => judge("unclear") }, "Unclear")))));
}

function drawRecording() {
  const ready = match.recordings.filter((r) => r.status === "ready");
  if (!ready.length) {
    ui.stage.replaceChildren(h("p", {}, match.recordings.some((r) => r.status === "recording")
      ? "The recording is ready to watch after the match is finished." : "There is no recording of this match."));
    return;
  }
  const view = player(ready, (r) => `/api/recordings/${r.id}/video`, 0);
  const type = h("select", {}, options(typePairs()));
  const side = h("select", {}, options(sidePairs()));
  ui.stage.replaceChildren(h("div.judge", {}, view.node, h("div.stack", {},
    h("h2", {}, "Add a missed event"),
    h("p", {}, "Pause the video at the exact moment, then add it."),
    field("What happened", type), field("Who (winner, for a pin)", side),
    h("div", {}, h("button.main", {
      disabled: match.state !== "finished",
      onclick: () => attempt(async () => {
        match = await api(`/matches/${match.id}/missed-event`, { type: type.value, side: side.value, t: view.time() });
        drawEvents();
        toast("Missed event saved");
      }),
    }, "Add missed event")))));
}

export function matchChanged(changed) {
  if (!ui || !match || changed.id !== match.id) return;
  const hadRecording = match.recordings.some((r) => r.status === "ready");
  match = changed;
  drawEvents();
  // Redraw the video only if it was waiting, so a half-filled review is kept.
  if (ui.waiting || (eventId === null && !hadRecording)) drawStage();
}
