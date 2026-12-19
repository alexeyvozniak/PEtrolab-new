// @vitest-environment jsdom
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render } from "@testing-library/react";
import { PlotCanvas } from "../src/PlotWorkspace";

afterEach(cleanup);

function adjacentPoints() {
  const onSelect = vi.fn();
  const onOpenAnalysis = vi.fn();
  const data = { kind: "ternary", axes: ["SiO2", "Al2O3", "MgO"].map(field => ({ field, unit: "wt.%" })) };
  const points = ["first", "last"].map((id, i) => ({
    analysis_id: id, label: id, source_name: "test", values: [41 + i, 25, 30],
    u: 0.4 + i * 0.01, v: 0.3, opacity: 1,
  }));
  const { container } = render(<PlotCanvas data={data} points={points} selected={new Set()}
    colorFor={() => "black"} onSelect={onSelect} onOpenAnalysis={onOpenAnalysis}/>);
  const svg = container.querySelector("svg.plot-canvas");
  svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 460, height: 280 });
  svg.setPointerCapture = () => {};
  const first = svg.querySelector(".plot-point");
  const x = Number(first.getAttribute("cx"));
  const y = Number(first.getAttribute("cy"));
  const choose = (target, dx) => {
    const coords = { bubbles: true, clientX: x + dx, clientY: y, button: 0 };
    fireEvent(target, new MouseEvent("pointerdown", coords));
    fireEvent(svg, new MouseEvent("pointerup", coords));
  };
  return { onSelect, onOpenAnalysis, choose, first, svg, x, y };
}

test("a captured pointer keeps the pressed marker even within a neighbour's hit radius", () => {
  const { onSelect, choose, first } = adjacentPoints();
  choose(first, -1);
  expect(onSelect.mock.calls[0][0]).toEqual(["first"]);
});

test("double click opens the pressed analysis on a dense ternary plot", () => {
  const { onOpenAnalysis, first, x, y } = adjacentPoints();
  fireEvent.doubleClick(first, { clientX: x - 1, clientY: y });
  expect(onOpenAnalysis).toHaveBeenCalledWith("first");
});

test("a click on blank canvas uses the nearest marker within tolerance only", () => {
  const { onSelect, choose, svg, x, y, onOpenAnalysis } = adjacentPoints();
  choose(svg, 1);
  expect(onSelect.mock.calls[0][0]).toEqual(["first"]);
  fireEvent.doubleClick(svg, { clientX: x + 1, clientY: y });
  expect(onOpenAnalysis).toHaveBeenCalledWith("first");
  choose(svg, 30);
  expect(onSelect.mock.calls[1][0]).toEqual([]);
});
