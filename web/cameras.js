import { api, app, attempt, clock, field, h, openDialog, options, toast } from "./lib.js";

const POSITIONS = [["front", "Front, referee's side"], ["opposite", "Opposite side"], ["overhead", "Overhead"], ["other", "Other"]];
const STATUS = { ok: "Working", starting: "Starting", off: "Off" };
export const PARTS = [
  ["pin_pad_near", "Near pin pad", 4], ["pin_pad_far", "Far pin pad", 4],
  ["elbow_pad_left", "Left elbow pad", 4], ["elbow_pad_right", "Right elbow pad", 4],
  ["peg_near", "Near peg", 1], ["peg_far", "Far peg", 1], ["centre_line", "Centre line", 2],
];

let root, grid, timer;

export function open(element) {
  root = element;
  grid = h("div.cams");
  root.replaceChildren(h("div.stack", {},
    h("div.row", {}, h("h1", {}, "Cameras"),
      h("button.main", { onclick: () => addDialog("file") }, "Add video file"),
      h("button", { onclick: () => addDialog("usb") }, "Add live camera")),
    grid));
  camerasChanged();
  timer = setInterval(refreshPictures, 1000);
}

export function close() { clearInterval(timer); }

function refreshPictures() {
  for (const img of grid.querySelectorAll("img[data-camera]")) {
    img.src = `/api/cameras/${img.dataset.camera}/frame.jpg?width=480&${Date.now()}`;
  }
}

export function camerasChanged() {
  if (!app.cameras.length) {
    grid.replaceChildren(h("p", {}, "No cameras yet. Add a video of a match to try the app, or a live camera to record a real match."));
    return;
  }
  grid.replaceChildren(...app.cameras.map(card));
  refreshPictures();
}

const change = (camera, body) => attempt(() => api(`/cameras/${camera.id}`, body, "PATCH"));

function card(camera) {
  const img = h("img", { alt: `Picture from ${camera.name}` });
  img.dataset.camera = camera.id;
  return h("section.cam", {},
    h("div.screen", {}, camera.enabled && camera.status !== "lost" && img),
    h("h2", {}, camera.name),
    h("div.source.quiet", {}, camera.source),
    h(camera.status === "lost" ? "div.warn" : "div", {}, camera.status === "lost" ? camera.message : STATUS[camera.status],
      ". ", camera.calibration ? "Table marked" : "Table not marked yet"),
    camera.go_marks.length > 0 && h("div.row", {}, "Saved Go:", camera.go_marks.map((t) => h("button", {
      title: "Remove this Go mark", "aria-label": `Remove Go at ${clock(t)}`,
      onclick: () => change(camera, { go_marks: camera.go_marks.filter((m) => m !== t) }),
    }, `${clock(t)} ×`))),
    h("div.row", {},
      h("button", { disabled: camera.status !== "ok", onclick: () => calibrate(camera) }, "Mark the table"),
      h("button", { onclick: () => change(camera, { enabled: !camera.enabled }) }, camera.enabled ? "Turn off" : "Turn on"),
      h("button.plain", { onclick: () => attempt(async () => { await api(`/cameras/${camera.id}`, null, "DELETE"); toast("Camera removed"); }) }, "Remove")));
}

async function addDialog(kind) {
  const live = kind !== "file";
  const found = live ? null : await attempt(() => api("/videos"));
  const name = h("input", { required: true, maxLength: 100, value: live ? "Front camera" : "" });
  const position = h("select", {}, options(POSITIONS));
  const type = h("select", {}, options([["usb", "USB camera"], ["network", "Network camera (RTSP)"]]));
  const source = h("input", { required: true, maxLength: 1000, value: live ? "0" : "" });
  const label = h("span", {}, live ? "Camera number, 0 is the first" : "Full path of the video");
  type.onchange = () => {
    const usb = type.value === "usb";
    label.textContent = usb ? "Camera number, 0 is the first" : "Address";
    source.value = usb ? "0" : "";
    source.placeholder = usb ? "" : "rtsp://192.168.1.20/stream";
  };
  const file = h("select", {}, options([...(found?.files ?? []).map((f) => [f.path, f.name]), ["", "Another file"]]));
  const sourceField = h("label.field", {}, label, source);
  const filePicked = () => {
    sourceField.hidden = file.value !== "";
    source.value = file.value;
    name.value = file.value ? file.selectedOptions[0].text.replace(/\.\w+$/, "") : "";
  };
  if (!live) { file.onchange = filePicked; filePicked(); }
  const form = h("form.stack", {
    onsubmit: (event) => {
      event.preventDefault();
      attempt(async () => {
        await api("/cameras", { name: name.value, position: position.value, kind: live ? type.value : "file", source: source.value });
        dialog.close();
        toast(live ? "Camera added" : "Video added");
      });
    },
  },
  h("h2", {}, live ? "Add live camera" : "Add video file"),
  live ? field("Type", type) : field("Video", file),
  sourceField,
  !live && h("p.quiet", {}, `To see your videos in this list, copy them to ${found?.folder}`),
  field("Name", name), field("Where it stands", position),
  h("div.row", {}, h("button.main", {}, live ? "Add camera" : "Add video"),
    h("button", { type: "button", onclick: () => dialog.close() }, "Cancel")));
  const dialog = openDialog(h("dialog", {}, form));
}

function calibrate(camera) {
  const saved = camera.calibration ?? {};
  // Every part is a list of points here, or null if the camera cannot see it.
  // Pegs are saved as a single point.
  const points = Object.fromEntries(PARTS.map(([key, , count]) =>
    [key, saved[key] === null ? null : saved[key] ? (count === 1 ? [saved[key]] : saved[key].map((p) => p)) : []]));
  const firstOpen = () => PARTS.findIndex(([key, , count]) => points[key] && points[key].length < count);
  let current = Math.max(0, firstOpen());

  const canvas = h("div.canvas", {
    onpointerdown: (event) => {
      const [key, , count] = PARTS[current];
      const box = canvas.getBoundingClientRect();
      const share = (value, size) => Math.min(1, Math.max(0, value / size));
      if (!points[key] || points[key].length >= count) points[key] = [];
      points[key].push([share(event.clientX - box.left, box.width), share(event.clientY - box.top, box.height)]);
      if (points[key].length === count && firstOpen() >= 0) current = firstOpen();
      draw();
    },
  });
  const img = h("img", { src: `/api/cameras/${camera.id}/frame.jpg?${Date.now()}`, alt: "Picture to mark", draggable: false });
  const steps = h("div.steps");
  const hint = h("p");
  const save = h("button.main", {
    onclick: () => attempt(async () => {
      const calibration = Object.fromEntries(PARTS.map(([key, , count]) => [key, points[key] && count === 1 ? points[key][0] : points[key]]));
      await api(`/cameras/${camera.id}`, { calibration }, "PATCH");
      dialog.close();
      toast("Table marks saved");
    }),
  }, "Save marks");
  const unseen = h("button", {
    onclick: () => {
      points[PARTS[current][0]] = null;
      if (firstOpen() >= 0) current = firstOpen();
      draw();
    },
  }, "The camera cannot see this part");

  function draw() {
    const shapes = PARTS.filter(([key, , count]) => count > 1 && points[key]?.length > 1).map(([key]) => {
      const side = key.endsWith("left") ? "left" : key.endsWith("right") ? "right" : key;
      const tag = key === "centre_line" ? "polyline" : "polygon";
      return `<${tag} class="${side}" points="${points[key].map(([x, y]) => `${x * 100},${y * 100}`).join(" ")}"/>`;
    });
    const svg = h("div");
    svg.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none">${shapes.join("")}</svg>`;
    const dots = Object.values(points).filter(Boolean).flat().map(([x, y]) => {
      const dot = h("b");
      dot.style.left = `${x * 100}%`;
      dot.style.top = `${y * 100}%`;
      return dot;
    });
    canvas.replaceChildren(img, svg.firstChild, ...dots);
    steps.replaceChildren(...PARTS.map(([key, text, count], i) => h("button", {
      "aria-pressed": i === current,
      onclick: () => { current = i; if (!points[key] || points[key].length >= count) points[key] = []; draw(); },
    }, points[key] ? `${text} ${points[key].length}/${count}` : `${text}: not visible`)));
    const [, text, count] = PARTS[current];
    const done = firstOpen() < 0;
    hint.textContent = done ? "All marked. Choose a part to mark it again, or save."
      : `${text}: click ${count === 4 ? "its four corners, in order around the pad" : count === 2 ? "its two ends" : "its middle"}.`;
    save.disabled = !done || Object.values(points).every((p) => p === null);
  }
  draw();
  const dialog = openDialog(h("dialog.wide.stack", {}, h("h2", {}, `Mark the table in ${camera.name}`), hint,
    h("div.calib", {}, canvas, h("div.stack", {}, steps, unseen,
      h("div.row", {}, save, h("button", { onclick: () => dialog.close() }, "Cancel"))))));
}
