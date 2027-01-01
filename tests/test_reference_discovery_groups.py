"""Discovery grouping is metadata-only, never formula/species inference."""
import csv
from pathlib import Path
import unittest
from petrolab.reference_discovery_groups import DISCOVERY_VOCABULARY_VERSION,PHASE_DISCOVERY_GROUPS,discovery_classification,phases_for_discovery

ORE_EXPECTED = {'gold': ('native-element', 'gold-group'), 'native bismuth': ('native-element', 'arsenic-group'), 'pavonite': ('sulfosalt', 'pavonite-series'), 'tintinaite': ('sulfosalt', 'kobellite-series'), 'terrywallaceite': ('sulfosalt', 'lillianite-series'), 'freibergite': ('sulfosalt', 'tetrahedrite-group'), 'bournonite': ('sulfosalt', 'bournonite-series'), 'gudmundite': ('sulfide', 'arsenopyrite-group'), 'ullmannite': ('sulfide', 'cobaltite-group'), 'bismuthinite': ('sulfide', 'stibnite-series'), 'nisbite': ('antimonide', 'löllingite-group')}

NANPING = {'palermoite': ('phosphate', 'palermoite-bertossaite-pair'), 'bertossaite': ('phosphate', 'palermoite-bertossaite-pair'), 'strontiohurlbutite': ('phosphate', 'hurlbutite-group'), 'hurlbutite': ('phosphate', 'hurlbutite-group'), 'goyazite': ('phosphate', 'plumbogummite-group')}

TOLBACHIK_NEW = {ph: ('oxide','spinel-group') for ph in (
    'chromite','cuprospinel','franklinite','gahnite','magnesiochromite','magnesioferrite',
    'thermaerogenite','zincochromite')}

class TestDiscoveryGroups(unittest.TestCase):
    def test_explicit_hierarchy_distinguishes_class_group_and_phase(self):
        self.assertEqual(len(PHASE_DISCOVERY_GROUPS),109)
        self.assertEqual(discovery_classification('monazite')['mineral_class'],'phosphate')
        self.assertEqual(discovery_classification('monazite')['canonical_group'],'monazite-group')
        self.assertEqual(discovery_classification('apatite')['canonical_group'],'apatite-group')
        self.assertEqual(discovery_classification('xenotime')['canonical_group'],'xenotime-group')
        self.assertEqual(discovery_classification('rutile')['mineral_class'],'oxide')
        self.assertEqual(discovery_classification('spinel')['canonical_group'],'spinel-group')
        self.assertIn('zircon',phases_for_discovery(canonical_group='zircon-group'))
        self.assertIn('thorite',phases_for_discovery(canonical_group='zircon-group'))
        self.assertEqual(set(phases_for_discovery(mineral_class='phosphate')),{'apatite','apatite-1','apatite-2','monazite','xenotime','triplite','heterosite-purpurite','varulite','montebrasite'} | set(NANPING))
        self.assertNotIn('zircon',phases_for_discovery(mineral_class='oxide'))
        self.assertEqual(phases_for_discovery(mineral_class='halide'),('fluorite',))
        self.assertEqual(phases_for_discovery(mineral_class='nitrate'),())
    def test_preserves_v1_classification_with_additive_extensions(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-proposal.csv'
        with previous.open(encoding='utf-8',newline='') as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),52)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(DISCOVERY_VOCABULARY_VERSION,'2027.01.02.3')
        extra={'cr-spinel':('oxide','spinel-group'),'magnetite':('oxide','spinel-group'),
               'ilmenite':('oxide','ilmenite-group'),'nepheline':('silicate','feldspathoid-group'),
               'biotite':('silicate','mica-group'),'melilite':('silicate','melilite-group'),
               'monticellite':('silicate','monticellite-group'),
               'fluorite':('halide','fluorite-group'),'brucite':('hydroxide','brucite-group'),
               'prehnite':('silicate','prehnite-group'),'pumpellyite':('silicate','pumpellyite-group'),
               'tourmaline':('silicate','tourmaline-group'),'topaz':('silicate','topaz-group'),
               'petalite':('silicate','petalite-group'),'cassiterite':('oxide','rutile-group'),
               'columbite-group':('oxide','columbite-group'),'triplite':('phosphate','triplite-group'),
               'heterosite-purpurite':('phosphate','heterosite-purpurite-group'),'varulite':('phosphate','alluaudite-group'),
               'montebrasite':('phosphate','amblygonite-group'),
               'scheelite':('tungstate','scheelite-group'),'ferberite':('tungstate','wolframite-group'),
               'malayaite':('silicate','titanite-group'),'titanite-malayaite-solid-solution':('silicate','titanite-group'),'vesuvianite':('silicate','vesuvianite-group'),
               'sodalite':('silicate','feldspathoid-group'),'cancrinite':('silicate','feldspathoid-group'),
               'rhodochrosite':('carbonate','calcite-group'),'strontianite':('carbonate','aragonite-group'),
               'ancylite-(ce)':('carbonate','ancylite-group'),'euxenite':('oxide','euxenite-group'),
               'wöhlerite':('silicate','wöhlerite-group'),'loparite':('oxide','perovskite-group')}
        self.assertEqual({k:v for k,v in PHASE_DISCOVERY_GROUPS.items() if k not in {r['phase'] for r in rows}},extra | ORE_EXPECTED | NANPING | TOLBACHIK_NEW)
        self.assertEqual(set(phases_for_discovery(canonical_group='spinel-group')),{'cr-spinel','magnetite','spinel'} | set(TOLBACHIK_NEW))
        self.assertEqual(phases_for_discovery(canonical_group='ilmenite-group'),('ilmenite',))
        self.assertNotIn('monticellite',phases_for_discovery(canonical_group='melilite-group'))
        self.assertEqual(discovery_classification('chromite')['discovery_status'],'reviewed-phase')

    def test_additive_discovery_v3_preserves_v2_and_new_class_boundaries(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v2.csv'
        with previous.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),59)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(discovery_classification('fluorite')['mineral_class'],'halide')
        self.assertEqual(discovery_classification('brucite')['mineral_class'],'hydroxide')
        self.assertEqual(phases_for_discovery(mineral_class='halide'),('fluorite',))
        self.assertEqual(phases_for_discovery(mineral_class='hydroxide'),('brucite',))
        self.assertEqual(phases_for_discovery(canonical_group='prehnite-group'),('prehnite',))
        self.assertEqual(phases_for_discovery(canonical_group='pumpellyite-group'),('pumpellyite',))
        self.assertEqual(discovery_classification('halite')['discovery_status'],'unclassified')
        self.assertEqual(discovery_classification('pumpellyite-(mg)')['discovery_status'],'unclassified')

    def test_additive_discovery_v4_preserves_v3_and_family_boundaries(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v3.csv'
        with previous.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),63)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(discovery_classification('columbite-group')['canonical_group'],'columbite-group')
        self.assertEqual(discovery_classification('columbite-(mn)')['discovery_status'],'unclassified')
        self.assertEqual(discovery_classification('elbaite')['discovery_status'],'unclassified')
        self.assertEqual(set(phases_for_discovery(canonical_group='rutile-group')),{'rutile','cassiterite'})
        self.assertEqual(phases_for_discovery(canonical_group='tourmaline-group'),('tourmaline',))
        self.assertEqual(phases_for_discovery(canonical_group='alluaudite-group'),('varulite',))
        self.assertEqual(phases_for_discovery(canonical_group='amblygonite-group'),('montebrasite',))

    def test_additive_discovery_v5_preserves_v4_and_tungstate_identity(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v4.csv'
        with previous.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),72)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(phases_for_discovery(mineral_class='tungstate'),('ferberite','scheelite'))
        self.assertEqual(phases_for_discovery(canonical_group='scheelite-group'),('scheelite',))
        self.assertEqual(phases_for_discovery(canonical_group='wolframite-group'),('ferberite',))
        self.assertEqual(discovery_classification('wolframite')['discovery_status'],'unclassified')
        self.assertEqual(discovery_classification('hübnerite')['discovery_status'],'unclassified')
        self.assertNotIn('scheelite',phases_for_discovery(mineral_class='oxide'))

    def test_additive_discovery_v6_preserves_v5_and_mixed_titanite_malayaite_identity(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v5.csv'
        with previous.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),74)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(phases_for_discovery(canonical_group='titanite-group'),('malayaite','titanite','titanite-malayaite-solid-solution'))
        self.assertEqual(phases_for_discovery(canonical_group='vesuvianite-group'),('vesuvianite',))
        self.assertEqual(discovery_classification('vesuvianite?')['discovery_status'],'unclassified')
        self.assertEqual(discovery_classification('titanite-malayaite-solid-solution')['discovery_status'],'reviewed-phase')
        self.assertNotIn('malayaite',phases_for_discovery(mineral_class='oxide'))

    def test_additive_discovery_v7_keeps_all_v6_mappings_and_new_phases_explicit(self):
        previous=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v6.csv'
        with previous.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),77)
        for r in rows:
            self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        self.assertEqual(phases_for_discovery(canonical_group='feldspathoid-group'),('cancrinite','nepheline','sodalite'))
        self.assertEqual(phases_for_discovery(canonical_group='aragonite-group'),('strontianite',))
        self.assertEqual(phases_for_discovery(canonical_group='ancylite-group'),('ancylite','ancylite-(ce)'))
        self.assertEqual(phases_for_discovery(canonical_group='calcite-group'),('calcite','rhodochrosite'))
        self.assertEqual(phases_for_discovery(canonical_group='euxenite-group'),('euxenite',))
        self.assertEqual(phases_for_discovery(canonical_group='wöhlerite-group'),('wöhlerite',))
        self.assertEqual(phases_for_discovery(canonical_group='perovskite-group'),('loparite',))
        self.assertEqual(discovery_classification('WÖHLERITE')['canonical_group'],'wöhlerite-group')
        for p in ('euxenite-(y)','loparite-(ce)','wöhlerite?','columbite-(mn)','cancrinite?','aragonite'):
            self.assertEqual(discovery_classification(p)['discovery_status'],'unclassified')
        self.assertNotIn('strontianite',phases_for_discovery(canonical_group='calcite-group'))
        self.assertNotIn('euxenite',phases_for_discovery(canonical_group='columbite-group'))
        self.assertEqual(discovery_classification('loparite')['mineral_class'],'oxide')

    def test_unknown_and_source_alias_are_explicit_and_never_formula_guess(self):
        self.assertEqual(discovery_classification('barite')['discovery_status'],'reviewed-alias')
        self.assertEqual(discovery_classification('Dolomite-3')['canonical_group'],'dolomite-group')
        for p in ('zircon?','apatite?','unknown','calculated_mica','mixed oxide',None):
            result=discovery_classification(p)
            self.assertEqual(result['mineral_class'],'unclassified');self.assertEqual(result['canonical_group'],'unclassified')
            self.assertEqual(result['vocabulary_version'],DISCOVERY_VOCABULARY_VERSION)
        self.assertIsNone(discovery_classification('calcite',domain='whole-rock')['mineral_class'])
        with self.assertRaises(ValueError):phases_for_discovery(mineral_class='unclassified')
        with self.assertRaises(ValueError):phases_for_discovery(canonical_group='arbitrary-label')
    def test_jialong_and_gold_exact_reviewed_labels_only(self):
        for phase, (cls,group) in ORE_EXPECTED.items():
            self.assertEqual(PHASE_DISCOVERY_GROUPS[phase], (cls,group))
            self.assertIn(phase, phases_for_discovery(mineral_class=cls,canonical_group=group))
        self.assertEqual(phases_for_discovery(mineral_class='antimonide'), ('nisbite',))
        self.assertNotIn('nisbite', phases_for_discovery(mineral_class='sulfide'))
        self.assertNotIn('bismuthinite', phases_for_discovery(mineral_class='native-element'))
        self.assertEqual(phases_for_discovery(canonical_group='gold-group'), ('gold','native gold'))
        self.assertEqual(discovery_classification('Native gold')['discovery_status'], 'reviewed-alias')
        prior=Path(__file__).resolve().parents[1]/'docs/reference/discovery-phase-vocabulary-v7.csv'
        with prior.open(encoding='utf-8',newline='') as f: rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),85)
        for r in rows: self.assertEqual(PHASE_DISCOVERY_GROUPS[r['phase']],(r['mineral_class'],r['canonical_group']))
        for raw in ('electrum','argentotetrahedrite-(Fe)','freibergite?','Au-bearing pyrite','native Bi?'):
            self.assertEqual(discovery_classification(raw)['discovery_status'],'unclassified')
        self.assertIsNone(discovery_classification('nisbite',domain='whole-rock')['mineral_class'])

    def test_nanping_phosphate_browse_exact_and_no_identity_repair(self):
        for ph, expected in NANPING.items():
            self.assertEqual(PHASE_DISCOVERY_GROUPS[ph], expected)
        self.assertEqual(phases_for_discovery(canonical_group='hurlbutite-group'), ('hurlbutite','strontiohurlbutite'))
        self.assertEqual(discovery_classification('strontiohurbutite')['mineral_class'],'unclassified')
        self.assertEqual(discovery_classification('arsenogoyazite')['mineral_class'],'unclassified')
        self.assertNotIn('goyazite',phases_for_discovery(canonical_group='apatite-group'))

    def test_tolbachik_only_explicit_reviewed_oxyspinel_phase_labels(self):
        for ph in set(TOLBACHIK_NEW) | {'spinel','cr-spinel'}:
            result = discovery_classification(ph)
            self.assertEqual((result['mineral_class'],result['canonical_group']),('oxide','spinel-group'))
            self.assertEqual(result['discovery_status'],'reviewed-phase')
        for ph in ('chromite?', 'Cu-rich chromite', 'unknown spinel', 'greigite'):
            self.assertEqual(discovery_classification(ph)['discovery_status'],'unclassified')
        self.assertIsNone(discovery_classification('gahnite',domain='whole-rock')['mineral_class'])

if __name__=='__main__':unittest.main()
