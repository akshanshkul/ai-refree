import { api, app, attempt, toast } from "./lib.js";
import * as cameras from "./cameras.js";
import * as labels from "./labels.js";
import * as referee from "./referee.js";
import * as review from "./review.js";

const pages = { referee, review, cameras, labels };
const root = document.getElementById("page");
let page = null;

function show() {
  const [name, ...args] = location.hash.slice(1).split("/");
  page?.close?.();
  page = pages[name] ?? referee;
  for (const link of document.querySelectorAll(".top nav a")) {
    if (pages[link.hash.slice(1)] === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  root.replaceChildren();
  page.open(root, ...args);
}

function receive(message) {
  if (message.type === "tick") {
    app.tick = message;
    page?.tick?.(message);
  } else if (message.type === "cameras") {
    app.cameras = message.cameras;
    page?.camerasChanged?.();
  } else if (message.type === "match") {
    const match = message.match;
    const open = !["idle", "finished"].includes(match.state);
    if (open || app.match?.id === match.id) {
      app.match = open ? match : null;
      app.activeId = open ? match.id : null;
    }
    page?.matchChanged?.(match);
  }
}

async function load() {
  const status = await api("/status");
  app.types = status.event_types;
  app.canDetect = status.show_detection;
  app.activeId = status.active_match_id;
  app.cameras = await api("/cameras");
  app.match = app.activeId ? await api(`/matches/${app.activeId}`) : null;
  const health = document.getElementById("health");
  const low = status.free_gb < 15;
  health.textContent = low ? `Only ${status.free_gb} GB free. An hour of video needs about 6 GB` : `${Math.round(status.free_gb)} GB free`;
}

let connectedBefore = false;
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live`);
  ws.onmessage = (event) => receive(JSON.parse(event.data));
  ws.onopen = () => {
    if (connectedBefore) attempt(async () => { await load(); show(); toast("Connected again"); });
    connectedBefore = true;
  };
  ws.onclose = () => {
    if (connectedBefore) toast("Lost the connection to the app. Check that it is still running", true);
    setTimeout(connect, 1500);
  };
}

await attempt(load);
show();
connect();
addEventListener("hashchange", show);
