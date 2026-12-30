// Marks the table parts in many pictures, to train a model that finds the table.
import { PARTS } from "./cameras.js";
import { api, attempt, h, toast } from "./lib.js";

const CORNERS = ["top left corner", "top right corner", "bottom right corner", "bottom left corner"];
const PLACE = { 1: ["middle"], 2: ["top end", "bottom end"], 4: CORNERS };
// One entry per point to click: which part, and which point of it.
const STEPS = PARTS.flatMap(([key, name, count]) => PLACE[count].map((place) => ({ key, name, place })));
const NEAR_PX = 14;

let root, images, index, ui;
// undefined is not marked yet, null is hidden, [x, y] is a share of width and height.
let points, current, drag;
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
    title: h("strong"), count: h("span.quiet"), hint: h("p.hint"), parts: h("div.steps"),
    img: h("img", { alt: "Picture to mark", draggable: false, onload: fit }), marks: h("div"), loupe: h("div.loupe", { hidden: true }),
    save: h("button.main", { onclick: save }, "Save and next (Enter)"),
    copy: h("button", { onclick: copyPrevious }, "Copy last marks (C)"),
    corner: h("button", { onclick: () => hide(1) }, "Point is hidden (H)"),
    part: h("button", { onclick: () => hide(4) }, "Rest of part is hidden (J)"),
  };
  ui.canvas = h("div.canvas", { onpointerdown: down, onpointermove: move, onpointerup: up, onpointerleave: () => (ui.loupe.hidden = true) },
    ui.img, ui.marks, ui.loupe);
  root.replaceChildren(h("div.stack", {},
    h("div.row", {}, h("h1", {}, "Table labels"), ui.count, warning),
    h("div.calib", {}, h("div.stack", {}, ui.hint, ui.canvas),
      h("div.stack", {}, ui.title,
        h("div.row", {}, h("button", { onclick: () => go(index - 1) }, "Previous"), h("button", { onclick: () => go(index + 1) }, "Next"),
          h("button", { onclick: () => go(nextOpen()) }, "Next without marks")),
        ui.parts, ui.corner, ui.part,
        h("button", { onclick: undo }, "Undo last point (Backspace)"), ui.copy, ui.save,
        h("button.plain", { onclick: skip }, "Skip, this picture is no use")))));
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
const firstOpen = () => points.findIndex((p) => p === undefined);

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
  ui.img.src = "/api" + url("file", image.name);
  ui.loupe.style.backgroundImage = `url("${ui.img.src}")`;
  ui.ready = true;
  draw();
}

// As large as fits on the screen, whatever its shape.
function fit() {
  if (!ui) return;
  const { naturalWidth: w, naturalHeight: h } = ui.img;
  const scale = Math.min(ui.canvas.parentElement.clientWidth / w, (innerHeight * 0.76) / h);
  ui.canvas.style.width = `${w * scale}px`;
}

function draw() {
  const image = images[index];
  const done = images.filter((i) => i.status === "done").length;
  const skipped = images.filter((i) => i.status === "skipped").length;
  ui.count.textContent = `${done} of ${images.length} labelled${skipped ? `, ${skipped} skipped` : ""}`;
  ui.title.textContent = `${index + 1}. ${image.name}${image.status ? ` (${image.status === "done" ? "labelled" : "skipped"})` : ""}`;
  const step = STEPS[current];
  ui.hint.textContent = step ? `Click the ${step.name.toLowerCase()}: ${step.place}` : "All marked. Drag a point to correct it, then save.";
  ui.save.disabled = firstOpen() >= 0;
  ui.corner.disabled = ui.part.disabled = !step;
  ui.copy.disabled = !lastSaved;
  ui.parts.replaceChildren(...PARTS.map(([part, name, count]) => {
    const mine = STEPS.map((s, i) => (s.key === part ? points[i] : 0)).filter((p) => p !== 0);
    const hidden = mine.filter((p) => p === null).length;
    return h("button", {
      "aria-pressed": step?.key === part, title: "Mark this part again",
      onclick: () => {
        STEPS.forEach((s, i) => { if (s.key === part) points[i] = undefined; });
        current = STEPS.findIndex((s) => s.key === part);
        draw();
      },
    }, `${name} ${mine.filter((p) => p !== undefined).length}/${count}${hidden ? `, ${hidden} hidden` : ""}`);
  }));
  drawMarks();
}

function drawMarks() {
  const shapes = PARTS.filter(([, , count]) => count > 1).map(([part, , count]) => {
    const seen = STEPS.map((s, i) => (s.key === part ? points[i] : null)).filter(Boolean);
    const side = part.endsWith("left") ? "left" : part.endsWith("right") ? "right" : part;
    const tag = seen.length === 4 ? "polygon" : "polyline";
    return seen.length > 1 ? `<${tag} class="${side}" points="${seen.map(([x, y]) => `${x * 100},${y * 100}`).join(" ")}"/>` : "";
  });
  ui.marks.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none">${shapes.join("")}</svg>`;
  points.forEach((point, i) => {
    if (!point) return;
    const dot = h("b", { title: `${STEPS[i].name}, ${STEPS[i].place}` });
    dot.style.left = `${point[0] * 100}%`;
    dot.style.top = `${point[1] * 100}%`;
    ui.marks.append(dot);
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
  drag = { x: event.clientX, y: event.clientY, moved: false, index: distance(points[nearest]) < NEAR_PX ? nearest : -1 };
  ui.canvas.setPointerCapture(event.pointerId);
  event.preventDefault();
}

function move(event) {
  if (!ui.ready) return;
  const { box, point } = at(event);
  if (drag && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 3) drag.moved = true;
  if (drag?.moved && drag.index >= 0) {
    points[drag.index] = point;
    drawMarks();
  }
  // A magnifier beside the pointer, for exact corners.
  const zoom = 3, size = 150;
  ui.loupe.hidden = event.pointerType === "touch";
  const right = event.clientX - box.left + 24 + size < box.width;
  ui.loupe.style.left = `${event.clientX - box.left + (right ? 24 : -24 - size)}px`;
  ui.loupe.style.top = `${Math.min(Math.max(0, event.clientY - box.top - size / 2), box.height - size)}px`;
  ui.loupe.style.backgroundSize = `${box.width * zoom}px ${box.height * zoom}px`;
  ui.loupe.style.backgroundPosition = `${size / 2 - point[0] * box.width * zoom}px ${size / 2 - point[1] * box.height * zoom}px`;
}

function up(event) {
  if (!drag) return;
  const { moved, index: dragged } = drag;
  drag = null;
  if (moved && dragged >= 0) return draw();
  if (current >= 0) place(at(event).point);
}

function place(value) {
  points[current] = value;
  current = firstOpen();
  draw();
}

// ---- actions ----

let lastSaved = null;

function hide(count) {
  if (current < 0) return;
  const part = STEPS[current].key;
  for (let n = 0; n < count && current >= 0 && STEPS[current].key === part; n += 1) {
    points[current] = null;
    current = firstOpen();
  }
  draw();
}

function undo() {
  const last = points.findLastIndex((p, i) => p !== undefined && (current < 0 || i < current));
  if (last < 0) return;
  points[last] = undefined;
  current = last;
  draw();
}

function copyPrevious() {
  if (!lastSaved) return;
  points = lastSaved.map((p) => p && [...p]);
  current = firstOpen();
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
  drafts.delete(image.name);
  points = STEPS.map(() => undefined); // saved, so nothing to keep as a draft
  if (images.every((i) => i.status)) toast("Every picture is done");
  await go(nextOpen());
}

function save() {
  if (firstOpen() >= 0 || !ui.ready) return;
  store({ status: "done", points: Object.fromEntries(PARTS.map(([part]) => [part, points.filter((_, i) => STEPS[i].key === part)])) });
}

function skip() {
  if (ui.ready) store({ status: "skipped" });
}

function key(event) {
  if (!ui?.ready || event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
  const action = {
    h: () => hide(1), j: () => hide(4), c: copyPrevious, backspace: undo, enter: save,
    arrowleft: () => go(index - 1), arrowright: () => go(index + 1),
  }[event.key.toLowerCase()];
  if (!action) return;
  event.preventDefault();
  action();
}
