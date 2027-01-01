import shapes from "./marks.json" with { type: "json" }; // marks.py draws the same shapes over the game

const { colours, sizes, signs, marks } = shapes;
const SLOT_HEIGHT = 1.05; // of a slot that is 1 wide

function svg(tag, properties, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(properties)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

const shape = (points, fill) => svg("polygon", { points: points.join(" "), fill });

function signShapes(mark, cutColour) {
  const { points, cut } = signs[marks[mark].sign];
  return [shape(points, colours[marks[mark].colour]), ...(cut.length ? [shape(cut, cutColour)] : [])];
}

function framePath(frame) {
  const left = sizes.inset + sizes.line / 2;
  const right = 1 - left;
  const bottom = SLOT_HEIGHT - left;
  const { arm, plate, freeAcross, freeDown } = sizes;
  if (frame === "closed") return `M${right} ${SLOT_HEIGHT * freeDown}V${left}H${left}V${bottom}H${freeAcross}`;
  if (frame === "corners") return `M${left} ${left + plate}V${left}H${left + plate}M${right - arm} ${left}H${right}V${left + arm}M${left} ${bottom - arm}V${bottom}H${left + arm}`;
  return `M${left + arm / 2} ${left}H${left}V${bottom}H${left + arm / 2}`;
}

export function slotMark(mark) {
  const { colour, frame, sign } = marks[mark];
  const corner = sizes.inset + sizes.line / 2;
  const middle = corner + (sizes.plate + sizes.line / 2) / 2 - sizes.sign / 2;
  const line = (width, stroke) => svg("path", { d: framePath(frame), fill: "none", stroke, "stroke-width": width, "stroke-linecap": "square" });
  return svg(
    "svg",
    { class: "slot-mark", viewBox: `0 0 1 ${SLOT_HEIGHT}`, preserveAspectRatio: "none", "aria-hidden": "true" },
    line(sizes.line + 2 * sizes.edge, colours.dark),
    ...(sign ? [svg("rect", { class: "slot-sign", x: corner, y: corner, width: sizes.plate, height: sizes.plate, fill: colours.dark })] : []),
    line(sizes.line, colours[colour]),
    ...(sign ? [svg("g", { class: "slot-sign", transform: `translate(${middle} ${middle}) scale(${sizes.sign})` }, ...signShapes(mark, colours.dark))] : []),
  );
}

// The sign stands before the word of the same meaning. "Worth a look" has no sign.
export const sign = (mark) => (mark && marks[mark].sign ? svg("svg", { class: "sign", viewBox: "0 0 1 1", "aria-hidden": "true" }, ...signShapes(mark, "var(--ground)")) : null);
