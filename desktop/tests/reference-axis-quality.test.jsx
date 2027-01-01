// @vitest-environment jsdom
import React from "react";
import {afterEach,expect,test,vi} from "vitest";
import {cleanup,render,screen,fireEvent,within} from "@testing-library/react";
import {ReferenceAxisQuality} from "../src/ReferenceAxisQuality";
afterEach(cleanup);
const datasets=[{dataset_id:"synthetic-quality",version:"1"}];
const filters={domain:"mineral",observation_kind:"measured",method:"EPMA"};
const axes=[{field:"CaO",unit:"wt.%"},{field:"MnO",unit:"wt.%"}];
const config={datasets,filters:{method:"EPMA"}};
const data={kind:"binary",axes};
const axis_status_counts=[{...axes[0],status_counts:{numeric:3}},{...axes[1],status_counts:{numeric:1,below_detection_limit:1,not_applicable:1}}];
const primary_exclusion_counts={below_detection_limit:1,not_applicable:1};
const base={total:3,eligible_axes_total:1,plottable_total:1,excluded_count:2,axis_status_counts,primary_exclusion_counts,exclusion_reason_counts:primary_exclusion_counts};
const response={...base,schema_version:1,kind:"binary",datasets,filters,axes,
  eligibility_basis:"exact_reported_field_unit_unique_measured_same_context",primary_reason_basis:"first_invalid_axis_in_requested_order_then_geometry",
  exclusion_reason_counts_overlap:true,project_method_equivalence_established:false,example_limit_per_primary_reason:3,
  dataset_counts:[{...datasets[0],...base,title:"Synthetic diagnostic fixture",domain:"mineral",observation_kind:"measured",
    row_method_counts:[{method:"EPMA",total:3,plottable_total:1,excluded_count:2}],row_method_breakdown_limited:false,
    eligible_measurement_contexts:[{method:"EPMA",measurement_set:"major",total:1,plottable_total:1,excluded_count:0}],measurement_context_breakdown_limited:false,
    primary_reason_examples:{below_detection_limit:[{source_record_id:"test-row",source_locator:"QA only row 2"}]}}]};
test("opt-in exact diagnostic explains exclusions, source context and examples without altering selection",async()=>{
 const api={axisQuality:vi.fn(async()=>response)};
 render(<ReferenceAxisQuality api={api} config={config} data={data} projection={{total:3,plottable_total:1}}/>);
 expect(api.axisQuality).not.toHaveBeenCalled();
 fireEvent.click(screen.getByRole("button",{name:"Почему справочные записи не построены?"}));
 const panel=screen.getByRole("region",{name:"Диагностика справочных осей"});
 await within(panel).findByText("Диагностика точных осей");
 expect(api.axisQuality).toHaveBeenCalledWith({datasets,filters,axes,kind:"binary"});
 expect(panel.textContent).toContain("Ниже предела обнаружения");expect(panel.textContent).toContain("Не применимо (помета источника)");
 expect(panel.textContent).toContain("EPMA · набор major · 1");
 fireEvent.click(within(panel).getByText("По отдельным осям и примеры исключённых записей"));
 expect(within(panel).getByText("test-row · QA only row 2")).toBeTruthy();
 expect(within(panel).getByText("До 3 примеров, не полный список.")).toBeTruthy();
 fireEvent.click(within(panel).getByRole("button",{name:"Закрыть"}));
 expect(within(panel).queryByText("Диагностика точных осей")).toBeNull();
});
test("mismatching diagnostic totals fail closed",async()=>{
 const api={axisQuality:vi.fn(async()=>({...response,plottable_total:2}))};
 render(<ReferenceAxisQuality api={api} config={config} data={data} projection={{total:3,plottable_total:1}}/>);
 fireEvent.click(screen.getByRole("button",{name:"Почему справочные записи не построены?"}));
 expect(await screen.findByRole("alert")).toBeTruthy();
 expect(screen.queryByText("Диагностика точных осей")).toBeNull();
});
