const main = document.getElementById("main");
const SCROLLERS = [".side", ".work", ".panel", ".settings"];
const isNarrow = () => matchMedia("(max-width: 1099px)").matches;
const byText = (selector, text) => [...main.querySelectorAll(selector)].find((node) => node.textContent === text);

// A page that the player is typing in, or an open item on a phone, is not redrawn.
export const isInUse = () =>
  Boolean(main.querySelector(".editor, .picker")) ||
  (main.contains(document.activeElement) && document.activeElement.matches("input, select")) ||
  (isNarrow() && Boolean(main.querySelector(".panel.is-open")));

export function keepPlace(redraw) {
  const side = main.querySelector(".side-button[aria-current] .side-title")?.textContent;
  const words = [...main.querySelectorAll("input[type=search]")].map((input) => input.value);
  const choices = [...main.querySelectorAll(".filters select")].map((select) => select.value);
  const choice = main.querySelector(".choice[aria-pressed=true]")?.firstChild.textContent;
  const card = main.querySelector("[data-card][aria-pressed]")?.dataset.card;
  const open = [...main.querySelectorAll("details[open] > summary")].map((summary) => summary.textContent);
  const scroll = SCROLLERS.map((selector) => main.querySelector(selector)?.scrollTop ?? 0);
  const pageScroll = document.documentElement.scrollTop;
  const focusedCard = document.activeElement?.dataset?.card;
  const focusedSide = document.activeElement?.querySelector?.(".side-title")?.textContent;

  redraw();

  const sideTitle = side && byText(".side-title", side);
  const sideButton = sideTitle?.closest(".side-button");
  if (sideButton && !sideButton.hasAttribute("aria-current")) sideButton.click();
  restore("input[type=search]", words, "input");
  restore(".filters select", choices, "change");
  if (choice) [...main.querySelectorAll(".choice")].find((button) => button.firstChild.textContent === choice)?.click();
  for (const text of open) byText("details > summary", text)?.parentElement.setAttribute("open", "");
  const findCard = (key) => key && main.querySelector(`[data-card="${CSS.escape(key)}"]`);
  findCard(card)?.click();
  SCROLLERS.forEach((selector, index) => main.querySelector(selector)?.scrollTo(0, scroll[index]));
  document.documentElement.scrollTop = pageScroll;
  const focused = findCard(focusedCard) ?? (focusedSide && byText(".side-title", focusedSide)?.closest("button"));
  focused?.focus({ preventScroll: true });
}

function restore(selector, values, event) {
  [...main.querySelectorAll(selector)].forEach((field, index) => {
    if (!values[index] || field.value === values[index]) return;
    field.value = values[index];
    field.dispatchEvent(new Event(event));
  });
}
