import test from "node:test";
import assert from "node:assert/strict";
import {measuredCalculation,formulaCalculation,uniqueFormulaRuns} from "../src/calculatedAxes.js";
const a=(field,unit="wt.%",method="EPMA",measurement_set="set")=>({field,unit,method,measurement_set});
test("exact measured operands and unit, no silent mixing",()=>{
 const result=measuredCalculation("ratio",[a("MgO"),a("FeO")]);assert.equal(result.unit,"ratio");assert.deepEqual(result.calculation.operands,[a("MgO"),a("FeO")]);
 assert.equal(measuredCalculation("sum",[a("Na2O"),a("K2O")]).unit,"wt.%");
 assert.throws(()=>measuredCalculation("sum",[a("MgO"),a("FeO","wt.%","EDS")]));
 assert.throws(()=>measuredCalculation("ratio",[a("MgO"),a("MgO")]));
 assert.equal(measuredCalculation("ratio",[a("La","ppm"),a("Yb","ppb")]).calculation.operands[1].unit,"ppb");
});
test("APFU requires explicit exact runs, never silently picks ambiguous",()=>{
 const series={method_id:"formula.mica",method_version:"1",method_definition_fingerprint:"a".repeat(64),runs:[{run_id:"r1",analysis_id:"a",fields:["apfu.Mg"]},{run_id:"r2",analysis_id:"a",fields:["apfu.Mg"]},{run_id:"r3",analysis_id:"b",fields:["apfu.Mg"]}]};
 assert.deepEqual(uniqueFormulaRuns(series,"apfu.Mg"),["r3"]);assert.throws(()=>formulaCalculation(series,"apfu.Mg",["r1","r2"]));
 assert.deepEqual(formulaCalculation(series,"apfu.Mg",["r2","r3"]).formula.run_ids,["r2","r3"]);
});

test("Mg number requires oxide mass concentrations and explicit iron basis",()=>{
 const f=measuredCalculation("mg_number",[a("MgO"),a("FeO")]);assert.equal(f.field,"Mg# (FeO)");assert.equal(f.unit,"mol.%");
 assert.equal(measuredCalculation("mg_number",[a("MgO"),a("FeOt")]).field,"Mg# (FeOt, total Fe)");
 assert.throws(()=>measuredCalculation("mg_number",[a("MgO"),a("Fe2O3")]));assert.throws(()=>measuredCalculation("mg_number",[a("MgO","ppm"),a("FeO","ppm")]));
});

test("P denominator has its own element_ratio field and atom/P unit",()=>{
 const series={method_id:"formula.monazite.1p",method_version:"1.0.0",method_definition_fingerprint:"b".repeat(64),formula_axis_unit:"atom/P",runs:[{run_id:"r1",analysis_id:"a",fields:["element_ratio.Th"]}]};
 const result=formulaCalculation(series,"element_ratio.Th",["r1"]);
 assert.equal(result.unit,"atom/P");
 assert.equal(result.field,"element_ratio.Th");
 assert.throws(()=>formulaCalculation(series,"apfu.Th",["r1"]));
 assert.throws(()=>formulaCalculation({...series,method_id:"formula.monazite.4o"},"element_ratio.Th",["r1"]));
 assert.throws(()=>formulaCalculation({...series,formula_axis_unit:"APFU"},"element_ratio.Th",["r1"]));
});

test("S denominator is atom/S, never APFU nor atom/P",()=>{
 const series={method_id:"formula.pyrite.1s",method_version:"1.0.0",method_definition_fingerprint:"b".repeat(64),formula_axis_unit:"atom/S",runs:[{run_id:"s1",analysis_id:"a",fields:["element_ratio.Fe"]}]};
 const result=formulaCalculation(series,"element_ratio.Fe",["s1"]);
 assert.equal(result.unit,"atom/S");
 assert.throws(()=>formulaCalculation({...series,formula_axis_unit:"atom/P"},"element_ratio.Fe",["s1"]));
 assert.throws(()=>formulaCalculation({...series,method_id:"formula.sphalerite.1s"},"element_ratio.Fe",["s1"]));
 assert.throws(()=>formulaCalculation(series,"apfu.Fe",["s1"]));
});

test("Only Al2O3 or MgO over measured SiO2 in explicit matching wt.% context",()=>{
 for(const [oxide,label] of [["Al2O3","Al/Si (molar)"],["MgO","Mg/Si (molar)"]]){
  const result=measuredCalculation("molar_cation_ratio",[a(oxide),a("SiO2")]);assert.equal(result.field,label);assert.equal(result.unit,"mol/mol");
 }
 for(const fields of [[a("FeOt"),a("SiO2")],[a("Al2O3"),a("SiO2","ppm")],[a("Al2O3"),a("SiO2","wt.%","EDS")],[a("Al2O3","wt.%",null),a("SiO2","wt.%",null)],[a("Al2O3"),a("MgO")]])
  assert.throws(()=>measuredCalculation("molar_cation_ratio",fields));
});
