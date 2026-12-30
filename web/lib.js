// Shared state and small helpers.
export const app = { cameras: [], match: null, types: {}, tick: null, activeId: null, canDetect: false };

export async function api(path, body, method) {
  const response = await fetch("/api" + path, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: body == null ? {} : { "Content-Type": "application/json" },
    body: body == null ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(Array.isArray(detail) ? detail.map((d) => d.msg).join(". ") : detail || "The app did not answer. Check that it is still running");
  }
  return data;
}

let toastTimer;
export function toast(text, bad = false) {
  const box = document.getElementById("toast");
  box.textContent = text;
  box.className = bad ? "bad" : "";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.textContent = ""), bad ? 6000 : 2500);
}

// Runs an action and shows its error, if any.
export async function attempt(action) {
  try {
    return await action();
  } catch (error) {
    toast(error.message, true);
  }
}

// h("button.main", { onclick }, "Text", child, ...)
export function h(spec, props = {}, ...children) {
  const [tag, ...classes] = spec.split(".");
  const node = document.createElement(tag);
  if (classes.length) node.className = classes.join(" ");
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null) continue;
    if (key in node && !key.startsWith("aria")) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export const field = (label, input) => h("label.field", {}, label, input);
export const options = (pairs, selected) =>
  pairs.map(([value, text]) => h("option", { value, selected: value === selected }, text));

export function clock(t) {
  const s = Math.max(0, t ?? 0);
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(2).padStart(5, "0")}`;
}

export const camera = (id) => app.cameras.find((c) => c.id === id);
export const cameraName = (id) => camera(id)?.name ?? "Camera";

export function sideName(match, side) {
  return side ? match[side + "_name"] : "";
}

export function eventText(match, event) {
  const { type, side } = event.label;
  const who = sideName(match, side);
  if (type === "pin") return who ? `Pin, ${who} wins` : "Pin";
  return who ? `${app.types[type]}, ${who}` : app.types[type];
}

export function openDialog(dialog) {
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove());
  dialog.showModal();
  return dialog;
}

// Remembered between visits, in this browser only.
export const reviewer = {
  get: () => localStorage.getItem("reviewer") ?? "",
  set: (name) => localStorage.setItem("reviewer", name),
};
