// @vitest-environment jsdom
import React from "react";
import { cleanup,render,screen,within } from "@testing-library/react";
import { afterEach,expect,test } from "vitest";
import { ReferenceInspector,ReferencePanelStatus,referenceExportNotes } from "../src/ReferenceOverlay";
import { readFileSync } from "node:fs";
afterEach(cleanup);
const m=(field,unit,raw,extra={})=>({field,unit,raw_token:raw,value_kind:"measured",source_cell:"B2",...extra});
const base={dataset_id:"pub",version:"v1",source_record_id:"record",phase:"apatite",observation_kind:"measured"};
const isotope=m("87Sr/86Sr","ratio","0.71940",{value:.71940,uncertainty:.00012,uncertainty_kind:"2SD (parenthetic last digits)",source_metadata:{full_published_cell:"0.71940(12)"}});
const zero=m("87Rb/86Sr","ratio","0.00000",{value:0,uncertainty_kind:"2SD (parenthetic last digits)",source_metadata:{full_published_cell:"0.00000(0)",rounded_zero_2SD:true}});
const initial={field:"87Sr/86Sr(i)",unit:"ratio",raw_token:"0.71900",value_kind:"source_derived",source_cell:"Table 4 data row 1, column 6"};
const row={...base,measurements:[isotope,zero],source_metadata:{derived_initial_ratio:initial},matched_axes:[{field:isotope.field,unit:isotope.unit,status:"numeric",value:isotope.value,measurement:isotope}]};
test("reported isotope 2SD and exact parenthetic tokens are shown, initial separate",()=>{
 render(<ReferenceInspector row={row}/>);
 const t=screen.getByRole("table",{name:"Состав из источника"});
 expect(t.textContent).toContain("0.71940 ratio");expect(t.textContent).toContain("0.71940(12)");expect(t.textContent).toContain("±0.00012 ratio · 2SD");
 expect(t.textContent).toContain("0.00000(0)");expect(t.textContent).toContain("округлено до 0");expect(t.textContent).not.toContain("±0 ratio");
 const info=screen.getByRole("region",{name:"Начальное изотопное отношение (расчёт источника)"});
 expect(info.textContent).toContain("87Sr/86Sr(i) = 0.71900 ratio");expect(info.textContent).toContain("не измеренное");expect(info.textContent).toContain(initial.source_cell);
 expect(t.textContent).not.toContain("0.71900");
});
test("unknown errors, explicitly reported zero error, measured zero, trace censor and blanks do not coalesce",()=>{
 const chem=[m("MgO","wt.%","0",{value:0}),m("La","ppm","<0.08",{value:null,qualifier:"below_detection_limit",detection_limit:.08}),m("Nd","ppm",null,{value:null,qualifier:"missing"}),m("Sr","ppb","300",{value:300,uncertainty:2,uncertainty_kind:"replicate SD"}),m("84Sr/86Sr","ratio","0.0565",{value:.0565}),m("84Sr/88Sr","ratio","0.00673",{value:.00673,uncertainty:0,uncertainty_kind:"reported SD"}),m("K2O","wt.%","1.0",{value:1,uncertainty_kind:"2SD"})];
 render(<ReferenceInspector row={{...base,measurements:chem,source_metadata:{derived_initial_ratio:{...initial,value_kind:"measured"}}}}/>);
 const t=screen.getByRole("table",{name:"Состав из источника"}),r=within(t).getAllByRole("row").slice(1);
 expect(r[0].textContent).toContain("0 wt.%");expect(r[0].textContent).not.toContain("Неопределённость");
 expect(r[1].textContent).toContain("<0.08 ppm");expect(r[1].textContent).toContain("ниже предела");
 expect(r[2].textContent).toContain("— ppm");expect(r[2].textContent).not.toContain("0 ppm");
 expect(r[3].textContent).toContain("±2 ppb · replicate SD");expect(r[4].textContent).toContain("Неопределённость: не указана");
 expect(r[5].textContent).toContain("±0 ratio · reported SD; точность не установлена");expect(r[6].textContent).toContain("2SD: не указана");
 expect(screen.queryByRole("region",{name:/Начальное изотопное отношение/})).toBeNull();
});
test("measured isotope projection and exported graphics disclose omitted intervals; non-ratio does not",()=>{
 const proj={rows:[row],total:1,plottable_total:1,filters:{observation_kind:"measured"},reference_projection_sha256:"hash"};
 const config={datasets:[{dataset_id:"pub",version:"v1"}],filters:{observation_kind:"measured"}};
 const {rerender}=render(<ReferencePanelStatus state="ready" projection={proj} catalog={[]} localCount={1}/>);
 expect(screen.getByText(/без интервалов неопределённости/)).toBeTruthy();expect(referenceExportNotes(proj,config,[],1).join(" ")).toContain("без интервалов неопределённости");
 const ordinary={...proj,rows:[{...row,matched_axes:[{field:"MgO",unit:"wt.%",status:"numeric",measurement:m("MgO","wt.%","0") }]}]};
 rerender(<ReferencePanelStatus state="ready" projection={ordinary} catalog={[]} localCount={1}/>);
 expect(screen.queryByText(/без интервалов неопределённости/)).toBeNull();expect(referenceExportNotes(ordinary,config,[],1).join(" ")).not.toContain("без интервалов неопределённости");
});
const realPath=process.env.PETROLAB_SR_REAL_PROJECTION;
test.skipIf(!realPath)("all 28 real Nanping rows render source cells and uncertainty from actual service",()=>{
 const projection=JSON.parse(readFileSync(realPath,"utf8")); expect(projection.rows).toHaveLength(28);const show=render(<ReferenceInspector row={projection.rows[0]}/>);
 for(const row of projection.rows){show.rerender(<ReferenceInspector row={row}/>);const t=screen.getByRole("table",{name:"Состав из источника"});const r=within(t).getAllByRole("row").slice(1);expect(r).toHaveLength(4);
  for(const [i,item] of row.measurements.entries()){expect(r[i].textContent).toContain(item.source_metadata.full_published_cell);expect(within(r[i]).getByTitle(item.uncertainty_kind)).toBeTruthy();expect(r[i].textContent).toContain("2SD (последние цифры в скобках)");if(Number.isFinite(item.uncertainty))expect(r[i].textContent).toContain(`±${item.uncertainty} ratio`);else if(item.source_metadata.rounded_zero_2SD)expect(r[i].textContent).toContain("округлено до 0");}
  expect(screen.getByRole("region",{name:/Начальное изотопное отношение/}).textContent).toContain(row.source_metadata.derived_initial_ratio.raw_token);
 }
});
