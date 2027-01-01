export function el(tag, properties = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "class") node.className = value;
    else if (name in node && typeof value !== "string") node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

// The same width as in styles.css. Below it, an open item is a panel over the right side of the page.
export const isNarrow = () => matchMedia("(max-width: 1249px)").matches;

export const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

export function emptyState(title, detail, action = null) {
  return el("div", { class: "empty" }, el("h2", {}, title), el("p", {}, detail), action);
}

export function picker(label, options, onchange) {
  const select = el("select", { onchange: () => onchange(select.value) });
  select.append(...options.map(([value, text]) => el("option", { value }, text)));
  return el("label", { class: "field" }, el("span", {}, label), select);
}

export function searchBox(label, oninput) {
  const input = el("input", { type: "search", oninput: () => oninput(input.value.trim().toLowerCase()) });
  return el("label", { class: "field field-search" }, el("span", {}, label), input);
}

export function sideButton({ title, detail, count, picture, dim, onclick }) {
  const image = picture === undefined ? null : el("span", { class: "face" }, picture ? el("img", { src: `/${picture}`, alt: "" }) : title[0]);
  return el(
    "button",
    { type: "button", class: `side-button${dim ? " is-dim" : ""}`, onclick },
    image,
    el("span", { class: "side-text" }, el("span", { class: "side-title" }, title), detail && el("small", {}, detail)),
    count ? el("span", { class: "side-count" }, String(count)) : null,
  );
}

export function markCurrent(container, current) {
  for (const button of container.querySelectorAll(".side-button")) {
    if (button === current) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}
