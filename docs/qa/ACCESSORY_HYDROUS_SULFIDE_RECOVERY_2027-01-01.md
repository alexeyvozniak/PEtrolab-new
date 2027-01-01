# Recognition verification after cloud restoration, 2027-01-01

Recovered baseline: exact tree `60ae3eab5a62e1ffdbf8faed7497cd2aab3ac72d`
from previously verified source candidate `415ee6259b89e1dddb09e80cdf823f07e3d13970`;
locally restored commit `684c6dcb38a487a0c97bb195e2e245123e9a75cf`. The two
subsequent recognition cycles were reconstructed from their recorded edits after
an executor reset, then re-tested against this exact tree and the restored
36-package reference archive. No claim that the earlier lost local commit IDs
or files were restored. This patch is a replacement successor to the recovered
baseline, not a GitHub main change. No private analytical records in the patch.

## Independent chemistry controls and published evidence

| Problem | New conservative target |
|---|---|
| CaF2 (explicit oxide-equivalent CaO and quantitative F/Ca near 2) formerly medium Ca-carbonate | Ca-F fluoride chemical phase, high; no species confirmation |
| High F without concordant F/Ca, absent structural evidence, Sr sulfate and genuine carbonate controls | no false ordinary carbonate, existing sulfate and carbonate-family suggestions retained |
| Pure SrCO3 formerly unidentified | Sr-carbonate-like family, medium, CO2 not inferred |
| FeNb2O6 / MnTa2O6 formerly high pyrochlore | Fe-Mn Nb-Ta oxide medium, no species/structure assertion |
| Genuine NaCaNb2O6F and possible pyrochlore | pyrochlore-supergroup medium where enough positive discriminants; otherwise generic Nb-Ta oxide medium |
| Mg3Si2O5(OH)4 previously olivine-high | serpentine-like silicate medium; independent elemental M/Si near 1.5 vs ideal olivine near 2 |
| Chlorite/smectite formerly unresolved or garnet | broad chlorite-smectite-like phyllosilicate medium, no polytype/layer identification |
| Low-subtotal alkaline framework previously plagioclase/nepheline | Na/Ca zeolite-like framework medium; no inferred H2O, Na/Ca dominance requires both quantitative |
| MgO-rich low-Si brucite/periclase-like chemistry | Mg-rich non-silicate medium, not an ordinary-carbonate attribution |
| Pyrite, galena, chalcopyrite, sphalerite all unresolved on elemental wt.% | broad Fe-disulfide, Pb-dominant, Cu-Fe or Zn-dominant sulfide-like chemical families, medium only |

Sulfide path uses positive quantitative elemental S and diagnostic metal mass
closure only (90–108 observed wt.%, source Total excluded) with measured
metal/S molar criteria. Oxide and elemental bases are not converted or pooled.
Optional unquantified components (including ND and <DL) are explicitly identified,
remain unknown, never treated as measured zero; incomplete diagnostic closure,
missing/censored S, substantial O and incompatible source header/basis block a
specific sulfide suggestion. This is not S=1 formula/APFU or a valence estimate.
For hydrous phases the sum of *known* numeric oxides is a chemical check only;
no water, OH, interlayer occupancy, polymorph or species inferred from the deficit.

## Recovered full reference matrix

`PetroLab-recognition-recovered-evidence.json`: 1,688 measured mineral records
with wt.% from 23 of the 36 restored packs were checked against both recovered
baseline and successor; trace-only/other-domain/aggregate records excluded.
636 direct candidate outputs changed, 395 strict verification outcomes changed,
and 0 classifier assignments were accepted automatically. Unchanged rows include
all the Poços direct candidates from the prior cycle; Wajilitage's 2 high-Mg
olivines (observed M/Si ~2.26–2.27) retain olivine chemical-family suggestions,
but are downgraded from high to medium confidence. No valid source record is
silently removed. One additional published amphibole formerly high olivine is now
unresolved; an additional chlorite gets a broad medium phyllosilicate candidate.

| Open primary source | Recovered predecessor → new direct results | Strict review after |
|---|---|---|
| Pinto et al. 2004 PACMANUS [pyrite](https://doi.org/10.1594/PANGAEA.779006), [chalcopyrite](https://doi.org/10.1594/PANGAEA.779007), [sphalerite](https://doi.org/10.1594/PANGAEA.779008), [galena](https://doi.org/10.1594/PANGAEA.779009) | 312 unresolved → 189 Fe-disulfide, 61 Cu-Fe, 36 Zn, 26 Pb, all medium | 312 medium chemical-family reviews, none accepted; optional ND explicit |
| Heft et al. 2008 [Pito Deep](https://doi.org/10.1594/PANGAEA.782657) | 234 chlorite unknown + 15 mixed layer (9 false medium garnet, 6 unknown) → 249 broad medium phyllosilicate | 75 medium, 174 insufficient; no garnet |
| Kodolányi & Pettke 2011 [Guatemala forearc](https://doi.org/10.1594/PANGAEA.779348) | 43 high olivine → 41 medium serpentine-like + 2 unresolved | 7 medium, 36 insufficient; zero false olivine |
| Viereck et al. 1986 [DSDP zeolites](https://doi.org/10.1594/PANGAEA.797432) | 4 high plagioclase, 2 medium nepheline and 4 medium zeolite-like → 5 medium Na-dominant and 5 medium Na-Ca framework | all 10 insufficient; no high feldspar |
| Zaitsev et al. 2026 [Kovdor](https://doi.org/10.1134/S0016702926600860) | 21 high pyrochlore → 19 medium pyrochlore-supergroup and 2 medium generic Nb-Ta oxide | all 21 insufficient, missing/censored quantitative core |

An additional 28 source-reported mixed serpentine/brucite rows deliberately
excluded from the staged reference pack were explored from its authorized raw
public file: 23 remain unresolved, 5 receive medium serpentine-like chemistry,
zero high or olivine/carbonate candidates. The mixture labels remain distinct;
not a single-mineral identification. Additional separate public-source manual
control before reset: Altenberger et al. 2024 [Tables 3–4](https://doi.org/10.5027/andgeov51n3-3691),
2 calcites, rhodochrosite, strontianite and columbite yielded correct broad
medium chemical families; three euxenites 2 unresolved/1 generic Nb-Ta, no
pyrochlore overcall. Those published data were read for verification only, not
inserted in the repository or treated as complete measured inputs.

## Service acceptance and scope

`tests/test_accessory_hydrous_sulfide_recovery.py` contains seven independent
synthetic tests, including true olivine (Fo and Fa), plagioclase, garnet,
nepheline, sulfide-vs-sulfate and elemental-vs-oxide controls, ambiguous and
censored cases. Real NDJSON subprocess imports two separate explicitly qualified
chemical bases: 5 elemental rows and 9 oxide rows, 129 raw measurement cells,
exact source labels/units/coordinates, ND and <DL numeric null, one explicitly
accepted Ca-F fluoride chemical family, no automatic or medium-confidence
acceptance, commit and restart. Provenance includes both reference catalogs and
the acceptance fingerprint includes the combined SHA-256. Native Windows not
run; no installer or main/push produced. Catalog: 115 general + 38 specialist
entries, 80 distinct chemical targets, 147 verified exact aliases; it is not a
complete IMA taxonomy or authoritative species determination. Further coverage
requires independent real contexts and evidence, not nearest guessing.
