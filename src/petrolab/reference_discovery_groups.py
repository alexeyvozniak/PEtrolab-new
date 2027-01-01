"""Versioned browsing metadata, independent of stored phase labels and scientific formula families.

This explicit taxonomy is not a classification algorithm, species determination,
IMA catalogue, stoichiometric model, or APFU formula-family mapping. Never use
it to change a stored source record or to select scientific formula calculations.
Only exact reviewed phase labels (and documented discovery aliases) are mapped.
"""
from __future__ import annotations

DISCOVERY_VOCABULARY_VERSION = '2027.01.02.3'
UNCLASSIFIED = 'unclassified'
MINERAL_CLASSES = ('silicate','oxide','phosphate','carbonate','sulfide','sulfate','halide',
                   'native-element','hydroxide','arsenate','vanadate','borate','nitrate',
                   'chromate','tungstate','molybdate','organic','sulfosalt','antimonide')
# (mineral_class, canonical_group): exact verified source canonical phase values.
# Group keys are stable UI identifiers, not assertions about structural identity.
_REVIEWED_GROUPS: dict[tuple[str,str],tuple[str,...]] = {
    ('silicate','amphibole-group'): ('amphibole','edenitric hornblende','k-richterite','magnesio-hornblende','tremolite'),
    ('silicate','pyroxene-group'): ('aegirine','clinopyroxene','orthopyroxene'),
    ('silicate','feldspar-group'): ('albite','k-feldspar','microcline','plagioclase'),
    ('silicate','mica-group'): ('biotite','mica','muscovite','phengite','phlogopite'),
    ('silicate','feldspathoid-group'): ('nepheline','sodalite','cancrinite'),
    ('silicate','melilite-group'): ('melilite',),
    ('silicate','monticellite-group'): ('monticellite',),
    ('silicate','garnet-group'): ('garnet',),
    ('silicate','olivine-group'): ('olivine',),
    ('silicate','chlorite-group'): ('chlorite',),
    ('silicate','serpentine-group'): ('antigorite','chrysotile'),
    ('silicate','mixed-layer-clay'): ('chlorite-smectite',),
    ('silicate','epidote-group'): ('epidote',),
    ('silicate','prehnite-group'): ('prehnite',),
    ('silicate','pumpellyite-group'): ('pumpellyite',),
    ('silicate','zeolite-group'): ('analcime','chabazite-na','natrolite'),
    ('silicate','zircon-group'): ('zircon','thorite'),
    ('silicate','titanite-group'): ('titanite','malayaite','titanite-malayaite-solid-solution'),
    ('silicate','vesuvianite-group'): ('vesuvianite',),
    ('silicate','wöhlerite-group'): ('wöhlerite',),
    ('silicate','tourmaline-group'): ('tourmaline',),
    ('silicate','topaz-group'): ('topaz',),
    ('silicate','petalite-group'): ('petalite',),
    ('silicate','quartz-group'): ('quartz',),
    ('oxide','hollandite-group'): ('hollandite',),
    ('oxide','pyrochlore-group'): ('pyrochlore',),
    ('oxide','rutile-group'): ('cassiterite','rutile'),
    ('oxide','columbite-group'): ('columbite-group',),
    ('oxide','spinel-group'): ('cr-spinel','magnetite','spinel','chromite','cuprospinel',
                              'franklinite','gahnite','magnesiochromite','magnesioferrite',
                              'thermaerogenite','zincochromite'),
    ('oxide','ilmenite-group'): ('ilmenite',),
    # Broad discovery families, never species or structural formula assignments.
    ('oxide','euxenite-group'): ('euxenite',),
    ('oxide','perovskite-group'): ('loparite',),
    # Measured Sr ratios/representative EPMA compositions remain independent of discovery.
    ('phosphate','palermoite-bertossaite-pair'): ('palermoite','bertossaite'),
    ('phosphate','hurlbutite-group'): ('hurlbutite','strontiohurlbutite'),
    ('phosphate','plumbogummite-group'): ('goyazite',),
    ('phosphate','apatite-group'): ('apatite',),
    ('phosphate','monazite-group'): ('monazite',),
    ('phosphate','xenotime-group'): ('xenotime',),
    ('phosphate','triplite-group'): ('triplite',),
    ('phosphate','heterosite-purpurite-group'): ('heterosite-purpurite',),
    ('phosphate','alluaudite-group'): ('varulite',),
    ('phosphate','amblygonite-group'): ('montebrasite',),
    ('carbonate','calcite-group'): ('calcite','rhodochrosite'),
    ('carbonate','aragonite-group'): ('strontianite',),
    ('carbonate','dolomite-group'): ('dolomite','ankerite','kutnohorite'),
    ('carbonate','norsethite-group'): ('norsethite',),
    ('carbonate','ancylite-group'): ('ancylite','ancylite-(ce)'),
    ('carbonate','bastnasite-group'): ('bastnäsite-(ce)','hydroxylbastnäsite-(ce)'),
    ('carbonate','synchysite-group'): ('synchysite',),
    ('carbonate','carbocernaite-group'): ('carbocernaite',),
    ('sulfide','pyrite-group'): ('pyrite',),
    ('sulfide','chalcopyrite-group'): ('chalcopyrite',),
    ('sulfide','galena-group'): ('galena',),
    ('sulfide','sphalerite-group'): ('sphalerite',),
    # Bibliography and the distinction between an IMA group, a series and a browse key:
    # docs/reference/ore-discovery-2027-01-02.md. Never a source-label rewrite.
    ('native-element', 'gold-group'): ('gold',),
    ('native-element', 'arsenic-group'): ('native bismuth',),
    ('sulfosalt', 'pavonite-series'): ('pavonite',),
    ('sulfosalt', 'kobellite-series'): ('tintinaite',),
    ('sulfosalt', 'lillianite-series'): ('terrywallaceite',),
    ('sulfosalt', 'tetrahedrite-group'): ('freibergite',),
    ('sulfosalt', 'bournonite-series'): ('bournonite',),
    ('sulfide', 'arsenopyrite-group'): ('gudmundite',),
    ('sulfide', 'cobaltite-group'): ('ullmannite',),
    ('sulfide', 'stibnite-series'): ('bismuthinite',),
    ('antimonide', 'löllingite-group'): ('nisbite',),
    ('sulfate','baryte-group'): ('baryte',),
    ('halide','fluorite-group'): ('fluorite',),
    ('hydroxide','brucite-group'): ('brucite',),
    ('tungstate','scheelite-group'): ('scheelite',),
    ('tungstate','wolframite-group'): ('ferberite',),
}
PHASE_DISCOVERY_GROUPS = {phase: group for group,phases in _REVIEWED_GROUPS.items() for phase in phases}
# Explicit known alternate spelling/source-generation labels for discovery only.
DISCOVERY_PHASE_ALIASES = {'native gold':'gold','barite':'baryte','bastnasite-(ce)':'bastnäsite-(ce)',
    'hydroxylbastnasite-(ce)':'hydroxylbastnäsite-(ce)',
    'dolomite-0':'dolomite','dolomite-1':'dolomite','dolomite-2':'dolomite','dolomite-3':'dolomite',
    'apatite-1':'apatite','apatite-2':'apatite'}


def discovery_classification(phase: str|None, *, domain: str='mineral') -> dict:
    """Return metadata only; unknown/whole-rock are explicit and fail closed."""
    if domain!='mineral':
        return {'mineral_class':None,'canonical_group':None,'discovery_status':'not-mineral','vocabulary_version':DISCOVERY_VOCABULARY_VERSION}
    key=phase.strip().casefold() if isinstance(phase,str) else ''
    canonical=DISCOVERY_PHASE_ALIASES.get(key,key)
    group=PHASE_DISCOVERY_GROUPS.get(canonical)
    if group is None:
        return {'mineral_class':UNCLASSIFIED,'canonical_group':UNCLASSIFIED,'discovery_status':'unclassified','vocabulary_version':DISCOVERY_VOCABULARY_VERSION}
    return {'mineral_class':group[0],'canonical_group':group[1],
            'discovery_status':'reviewed-alias' if key in DISCOVERY_PHASE_ALIASES else 'reviewed-phase',
            'vocabulary_version':DISCOVERY_VOCABULARY_VERSION}


def phases_for_discovery(*, mineral_class: str|None=None, canonical_group: str|None=None) -> tuple[str,...]:
    """Bounded explicit exact phase values for query expansion, no raw-group fallback.

    Unclassified requires an explicit query exclusion against the complete reviewed
    set (otherwise absent phases would look like no data). Known but empty classes
    intentionally return zero reviewed phases.
    """
    if mineral_class==UNCLASSIFIED or canonical_group==UNCLASSIFIED:
        raise ValueError('Unclassified discovery requires explicit exclusion over reviewed labels')
    if mineral_class is None and canonical_group is None:
        raise ValueError('Specify mineral class and/or canonical group')
    if mineral_class is not None and mineral_class not in MINERAL_CLASSES:
        raise ValueError('Unknown reviewed mineral class')
    if canonical_group is not None and canonical_group not in {g[1] for g in _REVIEWED_GROUPS}:
        raise ValueError('Unknown reviewed canonical group')
    phases={p for p,g in PHASE_DISCOVERY_GROUPS.items() if (mineral_class is None or g[0]==mineral_class) and (canonical_group is None or g[1]==canonical_group)}
    return tuple(sorted(phases|{p for p,q in DISCOVERY_PHASE_ALIASES.items() if q in phases}))
