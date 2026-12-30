// Marks the table parts in many pictures, to train a model that finds the table.
import { PARTS } from "./cameras.js";
import { api, attempt, h, toast } from "./lib.js";

const CORNERS = ["top left corner", "top right corner", "bottom right corner", "bottom left corner"];
const PLACE = { 1: ["bottom, where it meets the table"], 2: ["top end", "bottom end"], 4: CORNERS };
// One entry per point to click: which part, and which point of it.
const STEPS = PARTS.flatMap(([key, name, count]) => PLACE[count].map((place) => ({ key, name, place })));
const NEAR_PX = 14;
// Where each part is on the table map, seen from the camera: far at the top, near at the bottom.
const MAP = {
  centre_line: '<path d="M120 48V122"/>',
  pin_pad_far: '<path d="M88 27H152L154 41H86Z"/>', pin_pad_near: '<path d="M76 128H164L167 144H73Z"/>',
  elbow_pad_left: '<path d="M58 66H92L88 104H50Z"/>', elbow_pad_right: '<path d="M148 66H182L190 104H152Z"/>',
  peg_far: '<circle cx="120" cy="17" r="6"/>', peg_near: '<circle cx="120" cy="156" r="7"/>',
};

let root, images, index, ui;
let zoom = 1;
// undefined is not marked yet, null is hidden, [x, y] is a share of width and height.
let points, current, drag;
let history; // marked points in the order they were clicked, for undo
let drafts; // unfinished marks, kept while moving between pictures

export async function open(element) {
  root = element;
  drafts = new Map();
  const found = await attempt(() => api("/images"));
  if (!found) return;
  images = found.images;
  const warning = found.unsupported > 0 && h("p.warn", {},
    `${found.unsupported} pictures are HEIC, TIFF or RAW and cannot be opened. Convert them to JPG first.`);
  if (!images.length) {
    root.replaceChildren(h("section.setup.stack", {}, h("h1", {}, "Add your table pictures"),
      h("p", {}, "Copy JPG, PNG or WebP pictures into this folder, then open this page again. Folders inside it are fine."),
      h("p", {}, h("strong", {}, found.folder)), warning,
      h("div", {}, h("button.main", { onclick: () => open(root) }, "Look again"))));
    return;
  }
  ui = {
    title: h("span.quiet.name"), map: h("div.map"), done: h("i"), view: h("div.view", { onwheel: wheel }), count: h("span.quiet"), hint: h("p.hint"), help: h("p.quiet.help"), parts: h("div.steps"),
    img: h("img", { alt: "Picture to mark", draggable: false, onload: fit }), marks: h("div"), loupe: h("div.loupe", { hidden: true }),
    save: h("button.main", { onclick: save }, "Save and next"),
    suggest: found.can_suggest && h("button", { onclick: suggest }, "Let the app mark it (A)"),
    copy: h("button", { onclick: copyPrevious }, "Copy marks of last picture (C)"),
    mine: h("button.keep", { onclick: () => showMine(ui.gallery.hidden) }), gallery: h("div.stack", { hidden: true }),
    corner: h("button", { onclick: () => hide(1) }, "Hide point (H)"),
    part: h("button", { onclick: () => hide(4) }, "Not visible (J)"),
  };
  ui.canvas = h("div.canvas", { onpointerdown: down, onpointermove: move, onpointerup: up, onpointerleave: () => (ui.loupe.hidden = true) },
    ui.img, ui.marks, ui.loupe);
  ui.view.append(ui.canvas);
  root.replaceChildren(h("div.label", {},
    h("div.side", {}, h("div", {}, h("div.row", {}, h("h1", {}, "Table labels"), ui.count), h("div.progress", {}, ui.done)), warning,
      ui.map, ui.parts, ui.save,
      h("div.pair", {}, ui.part, ui.corner, h("button", { onclick: undo }, "Undo (Bksp)"),
        h("button", { onclick: skip }, "Skip (S)")),
      ui.suggest, ui.copy,
      h("div.trio", {}, h("button", { onclick: () => go(index - 1) }, "Previous"), h("button", { onclick: () => go(index + 1) }, "Next"),
        h("button", { onclick: () => go(nextOpen()) }, "Unmarked")),
      ui.mine),
    ui.work = h("div.work", {}, h("div", {}, ui.hint, ui.help), ui.view, ui.title), ui.gallery));
  document.addEventListener("keydown", key);
  addEventListener("resize", fit);
  await go(nextOpen());
}

export function close() {
  document.removeEventListener("keydown", key);
  removeEventListener("resize", fit);
  ui = null;
}

const nextOpen = () => {
  const after = images.findIndex((image, i) => i > (index ?? -1) && !image.status);
  const any = images.findIndex((image) => !image.status);
  return after >= 0 ? after : any >= 0 ? any : Math.min(index ?? 0, images.length - 1);
};
const url = (kind, name) => `/images/${kind}/${name.split("/").map(encodeURIComponent).join("/")}`;
const isOpen = (i) => points[i] === undefined;
const firstOpen = () => points.findIndex((p) => p === undefined);

// The rest of the same part first, then the parts after it, then any that were jumped over.
function nextStep(from) {
  const order = STEPS.map((_, i) => (from + i) % STEPS.length).filter(isOpen);
  return order.find((i) => STEPS[i].key === STEPS[from].key) ?? order[0] ?? -1;
}

function choosePart(number) {
  const [part] = PARTS[number];
  const mine = STEPS.map((_, i) => i).filter((i) => STEPS[i].key === part);
  if (!mine.some(isOpen)) mine.forEach((i) => { points[i] = undefined; }); // finished, so mark it again
  current = mine.find(isOpen);
  draw();
}

async function go(to) {
  if (to < 0 || to >= images.length) return;
  if (ui.ready && points.some((p) => p !== undefined)) drafts.set(images[index].name, points);
  ui.ready = false;
  index = to;
  const image = images[to];
  let marks = drafts.get(image.name);
  if (!marks && image.status) {
    const label = await attempt(() => api(url("label", image.name)));
    if (label?.points) marks = PARTS.flatMap(([part]) => label.points[part]);
  }
  if (!ui || index !== to) return; // moved on while loading
  points = marks ?? STEPS.map(() => undefined);
  current = firstOpen();
  history = [];
  skipping = -1;
  ui.img.src = "/api" + url("file", image.name);
  ui.loupe.style.backgroundImage = `url("${ui.img.src}")`;
  zoom = 1;
  ui.ready = true;
  draw();
  if (images[to + 1]) new Image().src = "/api" + url("file", images[to + 1].name); // so that it opens at once
}

// Every picture that has been labelled, with its marks, to check them at a glance.
function showMine(show, status = "done") {
  ui.gallery.hidden = !show;
  ui.work.hidden = show;
  root.firstChild.classList.toggle("checking", show); // the marking buttons act on the picture that is now out of sight
  draw();
  if (!show) return fit();
  const count = (kind) => images.filter((i) => i.status === kind).length;
  const cards = images.map((image, i) => ({ image, i })).filter(({ image }) => image.status === status).map(({ image, i }) => {
    const marks = image.points && PARTS.flatMap(([part]) => image.points[part]);
    const seen = image.points ? PARTS.filter(([part]) => image.points[part].some(Boolean)).map(([, name]) => name) : [];
    const overlay = h("div");
    if (marks) renderMarks(overlay, marks);
    return h("button.mine", { title: "Open this picture to correct it", onclick: () => openSaved(i) },
      h("div.canvas", {}, h("img", { src: "/api" + url("file", image.name), loading: "lazy", alt: "" }), overlay),
      h("strong", {}, `Picture ${i + 1}`), h("span.quiet", {}, seen.join(", ") || "Skipped"));
  });
  ui.gallery.replaceChildren(
    h("div.row", {}, h("h2", {}, "My labels"),
      ...[["done", "Labelled"], ["skipped", "Skipped"]].map(([kind, text]) =>
        h("button", { "aria-pressed": kind === status, onclick: () => showMine(true, kind) }, `${text} (${count(kind)})`))),
    h("p.quiet", {}, "Check that every mark sits on the right part. Click a picture to correct it."),
    cards.length ? h("div.mines", {}, ...cards) : h("p", {}, "Nothing here yet."));
}

async function openSaved(to) {
  const { name } = images[to];
  if (index === to) points = STEPS.map(() => undefined);
  drafts.delete(name); // show what was saved, as in the overview
  await go(to);
  if (ui) showMine(false);
}

// As large as fits on the screen, whatever its shape.
function fit() {
  if (!ui) return;
  const { naturalWidth: w, naturalHeight: h } = ui.img;
  if (!w) return;
  const height = Math.max(240, innerHeight - ui.view.getBoundingClientRect().top - scrollY - 44);
  const scale = Math.min(ui.view.parentElement.clientWidth / w, height / h);
  ui.view.style.width = `${w * scale}px`;
  ui.view.style.height = `${h * scale}px`;
  ui.canvas.style.width = `${w * scale * zoom}px`;
}

// Zooms on the place under the pointer, for tables that are far away.
function wheel(event) {
  event.preventDefault();
  if (!ui.ready || !event.deltaY) return;
  const view = ui.view.getBoundingClientRect();
  const x = event.clientX - view.left, y = event.clientY - view.top;
  const before = zoom;
  zoom = Math.min(6, Math.max(1, zoom * (event.deltaY < 0 ? 1.25 : 0.8)));
  const left = (ui.view.scrollLeft + x) * (zoom / before) - x, top = (ui.view.scrollTop + y) * (zoom / before) - y;
  fit();
  ui.view.scrollTo(left, top);
  ui.loupe.hidden = true;
}

function draw() {
  const image = images[index];
  const done = images.filter((i) => i.status === "done").length;
  const skipped = images.filter((i) => i.status === "skipped").length;
  ui.count.textContent = `${done} of ${images.length} labelled${skipped ? `, ${skipped} skipped` : ""}`;
  ui.done.style.width = `${((done + skipped) / images.length) * 100}%`;
  ui.title.textContent = `Picture ${index + 1} of ${images.length}: ${image.name}${image.status ? ` (${image.status === "done" ? "labelled" : "skipped"})` : ""}`;
  const step = STEPS[current];
  ui.hint.textContent = step ? `Click the ${step.name.toLowerCase()}: ${step.place}` : "All marked. Drag a point to correct it, then save.";
  ui.help.textContent = step ? `Not visible? Press J. Press 1 to ${PARTS.length} to choose another part. Scroll on the picture to zoom.` : "";
  // Often only a few parts can be seen, so saving does not ask about each of the others.
  const unseen = PARTS.filter(([part]) => !STEPS.some((s, i) => s.key === part && points[i])).length;
  ui.save.disabled = !points.some(Boolean);
  ui.save.textContent = unseen && !ui.save.disabled
    ? `Save, ${unseen} ${unseen === 1 ? "part" : "parts"} not visible (Enter)` : "Save and next (Enter)";
  ui.corner.disabled = ui.part.disabled = !step;
  ui.copy.disabled = !lastSaved;
  ui.mine.textContent = ui.gallery.hidden ? `Check my labels (${done + skipped})` : "Back to marking";
  ui.parts.replaceChildren(...PARTS.map(([part, name, count], number) => {
    const mine = STEPS.map((s, i) => (s.key === part ? points[i] : 0)).filter((p) => p !== 0);
    const hidden = mine.filter((p) => p === null).length;
    return h("button", {
      "aria-pressed": step?.key === part, title: "Mark this part",
      onclick: () => choosePart(number),
    }, `${number + 1}. ${name}: ${hidden === count ? "not visible"
      : `${mine.filter((p) => p !== undefined).length}/${count}${hidden ? `, ${hidden} hidden` : ""}`}`);
  }));
  ui.map.innerHTML = `<svg viewBox="0 0 240 186" role="img" aria-label="Map of the table, seen from the camera"><path class="top" d="M50 8H190L222 166H18Z"/>${
    PARTS.map(([part]) => {
      const mine = points.filter((_, i) => STEPS[i].key === part);
      const state = step?.key === part ? "now" : mine.some(Boolean) ? "marked" : mine.every((p) => p === null) ? "unseen" : "";
      return `<g class="${state}" data-part="${part}">${MAP[part]}</g>`;
    }).join("")}<text x="120" y="181">Camera side</text></svg>`;
  ui.map.querySelectorAll("g").forEach((g) => { g.onclick = () => choosePart(PARTS.findIndex(([part]) => part === g.dataset.part)); });
  drawMarks();
}

const drawMarks = () => renderMarks(ui.marks, points, STEPS[current]?.key);

function renderMarks(box, points, now) {
  const shapes = PARTS.filter(([, , count]) => count > 1).map(([part, , count]) => {
    const seen = STEPS.map((s, i) => (s.key === part ? points[i] : null)).filter(Boolean);
    const side = part.endsWith("left") ? "left" : part.endsWith("right") ? "right" : part;
    const tag = seen.length === 4 ? "polygon" : "polyline";
    return seen.length > 1 ? `<${tag} class="${side}" points="${seen.map(([x, y]) => `${x * 100},${y * 100}`).join(" ")}"/>` : "";
  });
  box.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none">${shapes.join("")}</svg>`;
  points.forEach((point, i) => {
    if (!point) return;
    const dot = h(STEPS[i].key === now ? "b.now" : "b", { title: `${STEPS[i].name}, ${STEPS[i].place}` });
    dot.style.left = `${point[0] * 100}%`;
    dot.style.top = `${point[1] * 100}%`;
    box.append(dot);
  });
}

// ---- pointer ----

function at(event) {
  const box = ui.img.getBoundingClientRect();
  const share = (value, size) => Math.min(1, Math.max(0, value / size));
  return { box, point: [share(event.clientX - box.left, box.width), share(event.clientY - box.top, box.height)] };
}

function down(event) {
  if (!ui.ready || event.button !== 0) return;
  const { box, point } = at(event);
  const distance = (p) => (p ? Math.hypot((p[0] - point[0]) * box.width, (p[1] - point[1]) * box.height) : Infinity);
  const nearest = points.reduce((best, p, i) => (distance(p) < distance(points[best]) ? i : best), 0);
  drag = { x: event.clientX, y: event.clientY, moved: false, from: event.shiftKey ? { point, points } : null, index: distance(points[nearest]) < NEAR_PX ? nearest : -1 };
  ui.canvas.setPointerCapture(event.pointerId);
  event.preventDefault();
}

function move(event) {
  if (!ui.ready) return;
  const { box, point } = at(event);
  if (drag && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 3) drag.moved = true;
  if (drag?.moved && drag.from) { // Shift moves all marks together
    const dx = point[0] - drag.from.point[0], dy = point[1] - drag.from.point[1];
    points = drag.from.points.map((p) => p && [Math.min(1, Math.max(0, p[0] + dx)), Math.min(1, Math.max(0, p[1] + dy))]);
    drawMarks();
  } else if (drag?.moved && drag.index >= 0) {
    points[drag.index] = point;
    drawMarks();
  }
  // A magnifier beside the pointer, for exact corners.
  const larger = 3, size = 150;
  ui.loupe.hidden = event.pointerType === "touch" || zoom > 1;
  const right = event.clientX - box.left + 24 + size < box.width;
  ui.loupe.style.left = `${event.clientX - box.left + (right ? 24 : -24 - size)}px`;
  ui.loupe.style.top = `${Math.min(Math.max(0, event.clientY - box.top - size / 2), box.height - size)}px`;
  ui.loupe.style.backgroundSize = `${box.width * larger}px ${box.height * larger}px`;
  ui.loupe.style.backgroundPosition = `${size / 2 - point[0] * box.width * larger}px ${size / 2 - point[1] * box.height * larger}px`;
}

function up(event) {
  if (!drag) return;
  const { moved, index: dragged, from } = drag;
  drag = null;
  if (from) return draw();
  if (moved && dragged >= 0) return draw();
  if (current >= 0) place(at(event).point);
}

function place(value) {
  points[current] = value;
  history.push(current);
  current = nextStep(current);
  draw();
}

// ---- actions ----

let lastSaved = null;
let skipping = -1;

function hide(count) {
  if (current < 0) return;
  const part = STEPS[current].key;
  for (let n = 0; n < count && current >= 0 && STEPS[current].key === part; n += 1) {
    points[current] = null;
    history.push(current);
    current = nextStep(current);
  }
  draw();
}

function undo() {
  while (history.length && isOpen(history.at(-1))) history.pop(); // cleared since
  const last = history.pop() ?? points.findLastIndex((p) => p !== undefined);
  if (last < 0) return;
  points[last] = undefined;
  current = last;
  draw();
}

function copyPrevious() {
  if (!lastSaved) return;
  points = lastSaved.map((p) => p && [...p]);
  history = [];
  current = firstOpen();
  draw();
}

// The table finder marks the picture, and the user corrects it.
async function suggest() {
  if (!images || !ui.suggest) return;
  const to = index;
  const found = await attempt(() => api(url("suggest", images[to].name)));
  if (!found || !ui || index !== to) return;
  const marks = PARTS.flatMap(([part]) => found.points[part]);
  if (!marks.some(Boolean)) return toast("The app does not find a table here. Mark it by hand");
  points = marks;
  history = [];
  current = -1;
  draw();
}

async function store(body) {
  const image = images[index];
  ui.ready = false;
  const saved = await attempt(() => api(url("label", image.name), body, "PUT"));
  if (!ui) return;
  ui.ready = true;
  if (!saved) return;
  if (saved.points) lastSaved = points;
  image.status = saved.status;
  image.points = saved.points;
  drafts.delete(image.name);
  points = STEPS.map(() => undefined); // saved, so nothing to keep as a draft
  if (images.every((i) => i.status)) toast("Every picture is done");
  await go(nextOpen());
}

function save() {
  if (!ui.ready || !points.some(Boolean)) return;
  points = points.map((p) => p ?? null); // what was not marked cannot be seen
  store({ status: "done", points: Object.fromEntries(PARTS.map(([part]) => [part, points.filter((_, i) => STEPS[i].key === part)])) });
}

function skip() {
  if (!ui.ready) return;
  if (points.some(Boolean) && skipping !== index) { // so that a slip does not lose marks
    skipping = index;
    return toast("This picture has marks. Skip again to throw them away");
  }
  store({ status: "skipped" });
}

function key(event) {
  if (!ui?.ready || !ui.gallery.hidden || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
  const number = Number(event.key) - 1;
  const action = PARTS[number] ? () => choosePart(number) : {
    h: () => hide(1), j: () => hide(4), c: copyPrevious, a: suggest, s: skip, backspace: undo, enter: save,
    arrowleft: () => go(index - 1), arrowright: () => go(index + 1),
  }[event.key.toLowerCase()];
  if (!action) return;
  event.preventDefault();
  action();
}
