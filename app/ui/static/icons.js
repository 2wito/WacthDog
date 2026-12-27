// Line drawings on a 24 by 24 grid, one per kind of sensor.

const SHAPES = {
  camera: ["M3 7h12v9H3z", "M15 10l6-3v9l-6-3", "M9 16v4", "M6 20h6"],
  radar: ["M12 21v-7", "M8 21h8", "M8.6 10.4a5 5 0 0 1 6.8 0", "M5.6 7.2a9.4 9.4 0 0 1 12.8 0", "M12 13.2v.6"],
  loop: ["M6 3L3 21", "M18 3l3 18", "M9 8h6v8H9z", "M12 3v2", "M12 19v2"],
  button: ["M12 3.4a1.8 1.8 0 1 0 .01 0", "M12 8v6", "M7.5 11.5L12 8l4.5 3.5", "M12 14l-3.5 7", "M12 14l3.5 7"],
  weather: ["M7 18h10a4 4 0 0 0 .4-8A6 6 0 0 0 6 10.8 3.7 3.7 0 0 0 7 18z"],
  light: ["M8 2h8v20H8z", "M12 5.5a1.2 1.2 0 1 0 .01 0", "M12 10.8a1.2 1.2 0 1 0 .01 0", "M12 16.1a1.2 1.2 0 1 0 .01 0"],
  other: ["M7 7h10v10H7z", "M10 3v4", "M14 3v4", "M10 17v4", "M14 17v4", "M3 10h4", "M3 14h4", "M17 10h4", "M17 14h4"],
};
const SVG = "http://www.w3.org/2000/svg"; // A name. Nothing is loaded from it.

export function sensorIcon(kind) {
  const icon = document.createElementNS(SVG, "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("class", "icon");
  icon.setAttribute("aria-hidden", "true"); // The type is written next to it.
  icon.dataset.kind = kind;
  for (const shape of SHAPES[kind]) {
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", shape);
    icon.append(path);
  }
  return icon;
}
