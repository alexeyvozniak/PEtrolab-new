"""Exact reported phase aliases, not chemical identification or IMA taxonomy.

The raw label remains the source evidence, including qualifiers. No fuzzy matches,
substring extraction, sample-name parsing or inference from a filename/sheet.
"""
import unicodedata
from .mineral_reference import MINERALS
from .alkaline_mineral_reference import ALKALINE_MINERALS

LABEL_VERSION = 'reported-phase-aliases-5'


def label_key(value):
    if not isinstance(value, str):
        return ''
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().replace('ё', 'е').split())


# Explicit English and Russian aliases to existing catalog names. Abbreviations
# are meaningful only in an explicitly mapped Mineral field, not IDs or notes.
EXACT_ALIASES = {
    'Ap': 'apatite', 'апатит': 'apatite',
    'фторапатит': 'fluorapatite', 'гидроксилапатит': 'hydroxylapatite', 'хлорапатит': 'chlorapatite',
    'Ol': 'olivine', 'оливин': 'olivine', 'форстерит': 'forsterite', 'фаялит': 'fayalite',
    'тефроит': 'tephroite', 'монтичеллит': 'monticellite', 'кирштейнит': 'kirschsteinite',
    'Cpx': 'clinopyroxene', 'клинопироксен': 'clinopyroxene', 'диопсид': 'diopside',
    'авгит': 'augite', 'эгирин': 'aegirine', 'жадеит': 'jadeite', 'геденбергит': 'hedenbergite',
    'омфацит': 'omphacite', 'Opx': 'orthopyroxene', 'ортопироксен': 'orthopyroxene',
    'энстатит': 'enstatite', 'ферросилит': 'ferrosilite', 'пижонит': 'pigeonite',
    'anthophyllite': 'Mg-Fe amphibole-like', 'антофиллит': 'Mg-Fe amphibole-like',
    'cummingtonite': 'Mg-Fe amphibole-like', 'куммингтонит': 'Mg-Fe amphibole-like',
    'grunerite': 'Mg-Fe amphibole-like', 'грюнерит': 'Mg-Fe amphibole-like',
    'gedrite': 'Mg-Fe amphibole-like', 'жедрит': 'Mg-Fe amphibole-like',
    'тремолит': 'tremolite', 'актинолит': 'actinolite', 'паргасит': 'pargasite',
    'керсутит': 'kaersutite', 'рибекит': 'riebeckite', 'арфведсонит': 'arfvedsonite',
    'глаукофан': 'glaucophane', 'Phl': 'phlogopite', 'флогопит': 'phlogopite',
    'Megacryst phlogopite': 'phlogopite', 'Bt': 'biotite', 'биотит': 'biotite',
    'аннит': 'annite', 'мусковит': 'muscovite', 'селадонит': 'celadonite', 'лепидолит': 'lepidolite',
    'Kfs': 'K-feldspar', 'калиевый полевой шпат': 'K-feldspar', 'микроклин': 'microcline',
    'ортоклаз': 'orthoclase', 'санидин': 'sanidine', 'Pl': 'plagioclase',
    'плагиоклаз': 'plagioclase', 'альбит': 'albite', 'Late Albite': 'albite', 'анортит': 'anorthite',
    'нефелин': 'nepheline', 'кальсилит': 'kalsilite', 'лейцит': 'leucite',
    'анальцим': 'analcime', 'содалит': 'sodalite', 'Grt': 'garnet', 'гранат': 'garnet',
    'пироп': 'pyrope', 'альмандин': 'almandine', 'спессартин': 'spessartine',
    'гроссуляр': 'grossular', 'андрадит': 'andradite', 'шорломит': 'schorlomite',
    'шпинель': 'spinel', 'хромит': 'chromite', 'магнетит': 'magnetite', 'ильменит': 'ilmenite',
    'гематит': 'hematite', 'рутил': 'rutile', 'анатаз': 'anatase', 'брукит': 'brookite',
    'бадделеит': 'baddeleyite', 'перовскит': 'perovskite', 'циркон': 'zircon', 'титанит': 'titanite',
    'монацит-(Ce)': 'monazite-(Ce)', 'монацит': 'monazite', 'ксенотим': 'xenotime',
    'эпидот': 'epidote', 'цоизит': 'zoisite', 'клиноцоизит': 'clinozoisite',
    'турмалин': 'tourmaline', 'ставролит': 'staurolite', 'кордиерит': 'cordierite',
    'силлиманит': 'sillimanite', 'кианит': 'kyanite', 'андалузит': 'andalusite',
    'кварц': 'quartz', 'кальцит': 'calcite', 'арагонит': 'aragonite', 'доломит': 'dolomite',
    'анкерит': 'ankerite', 'магнезит': 'magnesite', 'сидерит': 'siderite',
    'родохрозит': 'rhodochrosite', 'стронцианит': 'strontianite',
    'барит': 'barite', 'целестин': 'celestine', 'ангидрит': 'anhydrite', 'гипс': 'gypsum',
    'fluorite': 'Ca-F fluoride', 'флюорит': 'Ca-F fluoride',
    'columbite': 'Fe-Mn Nb-Ta oxide', 'колумбит': 'Fe-Mn Nb-Ta oxide',
    'tantalite': 'Fe-Mn Nb-Ta oxide', 'танталит': 'Fe-Mn Nb-Ta oxide',
    'pyrochlore group mineral': 'pyrochlore-supergroup', 'pyrochlore': 'pyrochlore-supergroup',
    'пирит': 'pyrite', 'марказит': 'marcasite', 'халькопирит': 'chalcopyrite',
    'сфалерит': 'sphalerite', 'вюртцит': 'wurtzite', 'галенит': 'galena',
    'пирротин': 'pyrrhotite', 'троилит': 'troilite', 'серпентин': 'serpentine-like silicate',
    'антигорит': 'antigorite', 'хризотил': 'chrysotile', 'лизардит': 'lizardite',
    'брусит': 'brucite', 'периклаз': 'periclase', 'хлорит': 'chlorite',
    'хлорит-смектит': 'chlorite-smectite', 'хлорит–смектит': 'chlorite-smectite',
    'chlorite–smectite': 'chlorite-smectite', 'клинохлор': 'clinochlore', 'шамозит': 'chamosite',
    'Analcite': 'analcime', 'Na-chabazite': 'chabazite-Na', 'Ca-chabazite': 'chabazite-Ca',
    'шабазит': 'chabazite', 'мезолит': 'mesolite', 'сколецит': 'scolecite', 'томсонит': 'thomsonite',
    'пирохлор': 'pyrochlore-supergroup', 'лопарит-(Ce)': 'loparite-(Ce)',
    'melilite': 'melilite-group', 'мелилит': 'melilite-group', 'окерманит': 'akermanite', 'геленит': 'gehlenite',
    'волластонит': 'wollastonite', 'пектолит': 'pectolite', 'натролит': 'natrolite',
    'эвдиалит': 'eudialyte', 'астрофиллит': 'astrophyllite', 'лампрофиллит': 'lamprophyllite',
}
CATALOG = (*MINERALS, *ALKALINE_MINERALS)
TARGETS = {label_key(m.name): m.chemical_target for m in CATALOG}
TARGETS.update({label_key(m.chemical_target): m.chemical_target for m in CATALOG})

# Generic mica/amphibole/pyroxene labels do not establish an individual target.
# Late mica is attested verbatim in Vlach et al. (2018), doi:10.1590/2317-4889201820170095.
FAMILY_ALIASES = {label_key(label): family for family, aliases in {
    'mica': ('mica', 'Late mica', 'слюда'),
    'amphibole': ('amphibole', 'amphiboles', 'амфибол', 'амфиболы', 'Amp'),
    'pyroxene': ('pyroxene', 'пироксен'),
    'sulfide': ('sulfide', 'sulphide', 'сульфид'),
    'zeolite': ('zeolite', 'цеолит'),
}.items() for label in aliases}
FAMILY_TARGETS = {family: frozenset(m.chemical_target for m in CATALOG if m.family == family)
                  for family in set(FAMILY_ALIASES.values())}
# Chemical-family compatibility only; no formula applicability is extended.
FAMILY_TARGETS["amphibole"] = FAMILY_TARGETS["amphibole"] | {"Mg-Fe amphibole-like"}


def reported_label(value):
    key = label_key(value)
    family = FAMILY_ALIASES.get(key)
    target = TARGETS.get(label_key(EXACT_ALIASES.get(key, key)))
    if family:
        return None, family, FAMILY_TARGETS[family]
    if target:
        if target in FAMILY_TARGETS["zeolite"]:
            return target, "zeolite", FAMILY_TARGETS["zeolite"]
        # Broad source labels support compatible subtype suggestions but never
        # imply an exact species assignment. E.g. garnet vs Ti-rich garnet.
        if target == 'garnet' and key in {'garnet', 'гранат', 'grt'}:
            return target, 'garnet', frozenset(m.chemical_target for m in CATALOG if m.family == 'garnet')
        return target, None, frozenset({target})
    return None, None, frozenset()


EXACT_ALIASES = {label_key(key): value for key, value in EXACT_ALIASES.items()}
