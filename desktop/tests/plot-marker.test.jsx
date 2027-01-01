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

test("literature markers open separate inspect action and never become Analysis IDs", () => {
  const onSelect = vi.fn(), onReferenceSelect = vi.fn(), onOpenAnalysis = vi.fn();
  const data = { kind:"binary", ticks:[[],[]], axes:[{field:"SiO2",unit:"wt.%"},{field:"MgO",unit:"wt.%"}] };
  const point={analysis_id:"own",label:"own",source_name:"own source",values:[40,20],u:.5,v:.5,opacity:1};
  const ref={dataset_id:"pub",version:"v1",source_record_id:"own",u:.5,v:.5,phase:"phlogopite"};
  const {container}=render(<PlotCanvas data={data} points={[point]} selected={new Set(["own"])} colorFor={()=>"#112233"}
    onSelect={onSelect} onOpenAnalysis={onOpenAnalysis} referencePoints={[ref]} onReferenceSelect={onReferenceSelect}/>);
  const marker=container.querySelector(".reference-point");
  fireEvent.keyDown(marker,{key:"Enter"});fireEvent.click(marker);fireEvent.doubleClick(marker);
  expect(onReferenceSelect).toHaveBeenNthCalledWith(1,ref);
  expect(onReferenceSelect).toHaveBeenNthCalledWith(2,ref);
  expect(onSelect).not.toHaveBeenCalled();expect(onOpenAnalysis).not.toHaveBeenCalled();
  expect(container.querySelector('.plot-point').getAttribute('aria-pressed')).toBe('true');
  const svg=container.querySelector('svg.plot-canvas');
  fireEvent.keyDown(svg,{key:'a',ctrlKey:true});expect(onSelect).toHaveBeenCalledWith(['own'],'replace');
});

test("reference pattern gaps stay disconnected; clicking a literature vertex does not select project analyses",()=>{
  const onSelect=vi.fn(),onReferenceSelect=vi.fn();
  const data={kind:"ree_pattern",normalization:{label:"Test",id:"test"},axes:[{field:"La",unit:"ppm"},{field:"Ce",unit:"ppm"},{field:"Nd",unit:"ppm"}],ticks:[[],[]]};
  const reference={dataset_id:"pub",version:"v0",source_record_id:"p",vertices:[{element:"La",u:0,v:.2,ratio:1},{element:"Ce",u:.5,v:null,ratio:null},{element:"Nd",u:1,v:.6,ratio:4}]};
  const {container}=render(<PlotCanvas data={data} points={[]} selected={new Set()} shape="rectangle" colorFor={()=>"#112233"} onSelect={onSelect} referencePoints={[reference]} onReferenceSelect={onReferenceSelect}/>);
  expect(container.querySelectorAll('.reference-point')).toHaveLength(2);
  expect(container.querySelector('.reference-series').getAttribute('d')).not.toContain(' L ');
  fireEvent.click(container.querySelector('.reference-point'));expect(onReferenceSelect).toHaveBeenCalledWith(reference);expect(onSelect).not.toHaveBeenCalled();
});
