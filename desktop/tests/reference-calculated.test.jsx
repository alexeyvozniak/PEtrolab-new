// @vitest-environment jsdom
import React from "react";
import { cleanup,render,screen,renderHook } from "@testing-library/react";
import { afterEach,expect,test,vi } from "vitest";
import { ReferenceInspector,ReferencePanelStatus,useReferenceProjection } from "../src/ReferenceOverlay";
afterEach(cleanup);
test("explicit calculated APFU provenance and measured operands remain separate",()=>{
 const row={dataset_id:"pub",version:"v1",source_record_id:"record",phase:"olivine",measurements:[{field:"SiO2",unit:"wt.%",raw_token:"40.22",source_cell:"B2",value_kind:"measured"}],matched_axes:[{field:"apfu.Si",unit:"APFU",value:1.002,status:"numeric",value_kind:"petrolab_calculated",measurements:[{field:"SiO2",raw_token:"40.22",unit:"wt.%",source_cell:"B2"}],calculation_provenance:{method_id:"olivine_oxygen_4",method_version:"1.0",oxygen_basis:4,iron_policy:"FeO"}}]};
 render(<ReferenceInspector row={row}/>);expect(screen.getByText("Рассчитано PetroLab из опубликованных измерений")).toBeTruthy();expect(screen.getByText("Кислородная основа: 4")).toBeTruthy();expect(screen.getByText(/olivine_oxygen_4/)).toBeTruthy();expect(screen.getByRole("table",{name:"Состав из источника"}).textContent).toContain("40.22 wt.%");
});
test("calculated exclusions show concrete reasons and source rows",()=>{
 const projection={plottable_total:0,total:2,calculated_axes:{definitions:[]},reference_projection_sha256:"hash",exclusion_reasons:{iron_basis_mismatch:2},exclusions:[{dataset_id:"d",version:"v",source_record_id:"one",reason:"iron_basis_mismatch",matched_axes:[]},{dataset_id:"d",version:"v",source_record_id:"two",reason:"iron_basis_mismatch",matched_axes:[]}]};
 render(<ReferencePanelStatus state="ready" projection={projection} catalog={[]} localCount={2}/>);expect(screen.getByText("Другая форма железа: 2")).toBeTruthy();expect(screen.getByText(/Исключённые записи литературы · 2/)).toBeTruthy();
});

test("APFU comparison requires an explicit mineral or mineral-group scope before calling service",()=>{
 const api={project:vi.fn()};const config={enabled:true,datasets:[{dataset_id:"pub",version:"v"}],filters:{}};
 const data={kind:"binary",projectQuery:{},projection_sha256:"hash",axes:[{field:"apfu.Mg",unit:"APFU",formula:{method_id:"formula.olivine.4o",run_ids:["run"]}},{field:"SiO2",unit:"wt.%"}]};
 const {result}=renderHook(()=>useReferenceProjection(api,config,data,true,"p"));expect(result.current.state).toBe("blocked");expect(result.current.note).toContain("выберите минерал или группу");expect(api.project).not.toHaveBeenCalled();
});

test("atom/P inspector makes the denominator explicit and keeps unused censored source operands separate",()=>{
 const row={dataset_id:"pub",version:"v1",source_record_id:"record",phase:"monazite",measurements:[{field:"P",unit:"wt.%",raw_token:"13.2",source_cell:"B2",value_kind:"measured"}],matched_axes:[{field:"element_ratio.Ce",unit:"atom/P",value:.4457,status:"numeric",value_kind:"petrolab_calculated",measurements:[{field:"P",raw_token:"13.2",unit:"wt.%",source_cell:"B2"}],calculation_provenance:{method_id:"formula.monazite.1p",method_version:"1.0.0",phosphorus_basis:1,unused_reference_element_context:[{field:"U",unit:"wt.%",raw_token:"BD",qualifier:"below_detection_limit"}]}}]};
 render(<ReferenceInspector row={row}/>);expect(screen.getByText(/не структурные APFU, не валентность/)).toBeTruthy();expect(screen.getByText(/Дополнительные элементы источника · 1/)).toBeTruthy();expect(screen.getByText(/U \(BD wt.%\)/)).toBeTruthy();expect(screen.getByRole("table",{name:"Состав из источника"}).textContent).toContain("13.2 wt.%");
});
