"""Independent partition ratio benchmarks; no fitted or extrapolated parameters."""
from copy import deepcopy
import unittest
from uuid import uuid4

from petrolab.ndjson_service import handle_request

DOI = "https://doi.org/10.1007/s00410-021-01831-3"


def pair(id="28/M20", mode="paired_experiment"):
    return {"mode":mode,"pair_id":id,"reference":DOI if mode=="paired_experiment" else "manual",
            "mineral_phase":"biotite","melt_material":"quenched_glass","conditions_note":"2 kbar, 800 °C, 30 days",
            "pairing_confirmed":True,"equilibrium_assumed":False}


def concentration(value, element, *, id="28/M20", phase="mineral", unit="wt.%", basis="element_mass",
                  kind="measured", qualifier=None, raw=None, limit=None, uncertainty=None):
    return {"pair_id":id,"source_locator":f"Table 1 / {id} / {element} / {phase}",
            "value":value,"unit":unit,"basis":basis,
            "basis_label":element if basis=="element_mass" else element+" oxide, same basis",
            "value_kind":kind,"raw_token":str(value) if raw is None and value is not None else raw,
            "qualifier":qualifier,"detection_limit":limit,"uncertainty":uncertainty}


def uncertainty(value, unit="wt.%", kind="standard_uncertainty_1sigma", **extra):
    return {"value":value,"unit":unit,"kind":kind,**extra}


def row(element="Ta", mineral=2, melt=4, *, id="28/M20", unit="ppm", basis="element_mass",
        kind="measured", model=None):
    return {"element":element,"mineral":concentration(mineral,element,id=id,unit=unit,basis=basis,kind=kind),
            "melt":concentration(melt,element,phase="melt",id=id,unit=unit,basis=basis,kind=kind),
            "uncertainty_model":model}


class PartitionCoefficientsTests(unittest.TestCase):
    def call(self, operation, payload):
        return handle_request({"protocol_version":"1.0","request_id":str(uuid4()),
                               "command":"partition.coefficients."+operation,"payload":payload})

    def test_published_biotite_glass_were_keppler_2021_table_1(self):
        # Published within-run means (5–15 microprobe analyses), wt.% same oxide.
        # Were & Keppler (2021), DOI above, Table 1, pp.4–5; CC BY 4.0.
        # Published D (and its reported SD) is a source-derived comparator, not input.
        cases=[("28/M20","Ta",.251,.133,.028,.002,1.89,.24,1.88721804511278,.21243048),
               ("28/M20","K",7.53,2.30,.12,.05,3.28,.13,3.27391304348,.0882472),
               ("75/M52","Rb",.644,.133,.068,.027,4.8,1.5,4.84210526316,1.10799932)]
        for id,element,cm,cl,sm,sl,published,dsd,expected,linear_sd in cases:
            with self.subTest(id=id,element=element):
                r=row(element,cm,cl,id=id,unit="wt.%",basis="same_reported_oxide_mass",kind="within_run_mean")
                r["mineral"]["uncertainty"]=uncertainty(sm,kind="replicate_sd")
                r["melt"]["uncertainty"]=uncertainty(sl,kind="replicate_sd")
                r["reported_d"]={"value":published,"raw_token":str(published),"source_locator":"Table 1 / "+id,
                                 "uncertainty_note":str(dsd)+" (published replicate SD)"}
                p=pair(id)
                if id=="75/M52": p["conditions_note"]="2 kbar, 775 °C, 35 days"
                result=self.call("calculate",{"pair":p,"rows":[r]})["result"]["results"][0]
                self.assertAlmostEqual(result["value"],expected,places=10)
                self.assertAlmostEqual(result["value"],published,delta=.05)
                self.assertIsNone(result["uncertainty"])
                self.assertEqual(result["reported_d_not_used"],r["reported_d"])
                self.assertEqual(result["value_kind"],"calculated")
                self.assertIn("ratio_of_within_run_means_not_mean_of_pointwise_ratios",result["warnings"])
                r["uncertainty_model"]={"quantity":"replicate_sd_dispersion","correlation":0}
                result=self.call("calculate",{"pair":p,"rows":[r]})["result"]["results"][0]
                self.assertAlmostEqual(result["uncertainty"]["value"],linear_sd,delta=2e-7)
                self.assertEqual(result["uncertainty"]["kind"],"linearized_dispersion_only")
                self.assertIn("replicate_dispersion_is_not_standard_uncertainty_or_published_D_error",result["warnings"])

    def test_published_garnet_glass_pertermann_2004(self):
        # Pertermann et al. (2004), Table 6 (run A343 garnet and glass),
        # Table 7 D_Y; same element ppm. https://doi.org/10.1029/2003GC000638
        p=pair("A343")
        p.update(reference="https://doi.org/10.1029/2003GC000638",mineral_phase="garnet",
                 conditions_note="2.9 GPa, 1390 °C, 24 h; MORB-like eclogite")
        r=row("Y",212,81,id="A343",unit="ppm",kind="within_run_mean",
              model={"quantity":"replicate_sd_dispersion","correlation":0})
        r["mineral"]["uncertainty"]=uncertainty(11,"ppm","replicate_sd")
        r["melt"]["uncertainty"]=uncertainty(2,"ppm","replicate_sd")
        r["reported_d"]={"value":2.62,"raw_token":"2.62","source_locator":"Table 7 / A343 / Y","uncertainty_note":"0.15"}
        result=self.call("calculate",{"pair":p,"rows":[r]})["result"]["results"][0]
        self.assertAlmostEqual(result["value"],2.617283950617284)
        self.assertAlmostEqual(result["value"],2.62,delta=.005)
        self.assertAlmostEqual(result["uncertainty"]["value"],.15039484744357387)
        self.assertEqual(result["uncertainty"]["kind"],"linearized_dispersion_only")

    def test_independent_standard_uncertainty_and_explicit_correlation(self):
        # D=2, uRm=0.1, uRl=0.2 (after conversion from k=2, 0.4).
        # independent u_D = sqrt((0.1/5)^2+(2*0.2/5)^2) = sqrt(.0068).
        r=row("Sr",10,5,model={"quantity":"standard_uncertainty","correlation":0})
        r["mineral"]["uncertainty"]=uncertainty(.1,"ppm")
        r["melt"]["uncertainty"]=uncertainty(.4,"ppm","expanded_uncertainty_k2")
        before=deepcopy(r)
        result=self.call("calculate",{"pair":pair(),"rows":[r]})["result"]["results"][0]
        self.assertEqual(result["value"],2)
        self.assertAlmostEqual(result["uncertainty"]["value"],.0824621125123532)
        self.assertEqual(result["input"],before)
        r["uncertainty_model"]["correlation"]=1
        self.assertAlmostEqual(self.call("calculate",{"pair":pair(),"rows":[r]})["result"]["results"][0]["uncertainty"]["value"],.06)
        r["mineral"]["uncertainty"]["kind"]="replicate_sd"
        result=self.call("calculate",{"pair":pair(),"rows":[r]})["result"]["results"][0]
        self.assertEqual(result["uncertainty_status"],"missing_or_incompatible_concentration_uncertainty")

    def test_missing_censored_zero_and_detection_limits(self):
        zero=row("Sr",0,10)
        meltzero=row("Ba",4,0)
        censored=row("La",None,10)
        censored["mineral"].update(raw_token="<0.2",qualifier="below_detection_limit",detection_limit=.2)
        no_limit=row("Ce",None,10)
        no_limit["mineral"].update(raw_token="<DL",qualifier="below_detection_limit")
        melt_bd=row("Nd",4,None)
        melt_bd["melt"].update(raw_token="<0.2",qualifier="below_detection_limit",detection_limit=.2)
        missing=row("Gd",4,None)
        missing["melt"].update(raw_token="",qualifier="missing")
        rows=[zero,meltzero,censored,no_limit,melt_bd,missing]
        response=self.call("calculate",{"pair":pair(),"rows":rows})["result"]
        self.assertEqual(response["summary"],{"numeric":1,"upper_bound":1,"excluded":4})
        results=response["results"]
        self.assertEqual(results[0]["value"],0)
        self.assertIn("explicit_zero_not_plottable_on_log_axis",results[0]["warnings"])
        self.assertEqual(results[1]["reason"],"zero_melt_denominator")
        self.assertEqual(results[2]["bound"],{"operator":"<","value":.02})
        self.assertIsNone(results[2]["value"])
        self.assertIn("upper_bound_conditional_on_nominal_melt_concentration",results[2]["warnings"])
        self.assertEqual(results[3]["reason"],"mineral_below_detection_limit")
        self.assertEqual(results[4]["reason"],"melt_below_detection_limit")
        self.assertEqual(results[5]["reason"],"melt_missing")

    def test_mismatch_and_unverified_derived_inputs_excluded(self):
        wrong_unit=row("Ta",2,4);wrong_unit["mineral"]["unit"]="ppb"
        wrong_basis=row("Nb",2,4);wrong_basis["melt"].update(basis="same_reported_oxide_mass",basis_label="Nb oxide")
        wrong_pair=row("Sr",2,4);wrong_pair["melt"]["pair_id"]="other run"
        source_derived=row("Rb",2,4);source_derived["mineral"]["value_kind"]="source_derived"
        aggregate=row("Ba",2,4);aggregate["melt"]["value_kind"]="cross_run_aggregate"
        negative=row("La",-2,4)
        scale=row("Ce",2,4);scale["mineral"]["raw_token"]="20"
        conflicting_limit=row("Nd",None,4);conflicting_limit["mineral"].update(raw_token="<0.08",qualifier="below_detection_limit",detection_limit=.1)
        result=self.call("calculate",{"pair":pair(),"rows":[wrong_unit,wrong_basis,wrong_pair,source_derived,aggregate,negative,scale,conflicting_limit]})["result"]
        self.assertEqual([r["reason"] for r in result["results"]],
            ["different_concentration_units","different_element_or_oxide_basis","different_experiment_pairs",
             "not_quantified_concentrations_of_this_pair","not_quantified_concentrations_of_this_pair",
             "concentration_outside_mass_domain","raw_token_numeric_value_mismatch","inconsistent_detection_limit"])

    def test_manual_values_are_conditional_and_whole_rock_not_melt(self):
        p=pair(mode="manual_pair")
        r=row("Ta",1,2,kind="user_supplied")
        answer=self.call("calculate",{"pair":p,"rows":[r]})["result"]
        self.assertEqual(answer["interpretation"],"apparent_mineral_melt_distribution_ratio")
        self.assertIn("pairing_and_values_manually_supplied_not_verified",answer["results"][0]["warnings"])
        p["equilibrium_assumed"]=True
        self.assertEqual(self.call("calculate",{"pair":p,"rows":[r]})["result"]["interpretation"],
                         "conditional_equilibrium_partition_coefficient")
        p["melt_material"]="whole-rock"
        self.assertEqual(self.call("calculate",{"pair":p,"rows":[r]})["error"]["code"],"INVALID_REQUEST")
