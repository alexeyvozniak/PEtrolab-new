"""Reproducible, source-specific reference-pack staging. Does not edit a project.

See docs/reference/specialized_sources.md for source, licence and import notes.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

import openpyxl
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from petrolab.analyte_dictionary import recognize_analyte

CC = 'https://creativecommons.org/licenses/by/4.0/'
GRIB_DOI = '10.1007/s00710-024-00879-w'
GRIB_FILE = 'https://media.springernature.com/original/springer-static/esm/art%3A10.1007%2Fs00710-024-00879-w/MediaObjects/710_2024_879_MOESM2_ESM.xlsx'
GRIB_SHA = '1dceea94bc36225eb9a40e9141234eda6540b4984fae58dd519c484b778fde65'
GRIB_CITATION = 'Smit, K.V., Agasheva, E.V., Woodland, S. et al. (2025), Age and evolution of the lithospheric mantle beneath the Grib kimberlite (NW Russia), Mineralogy and Petrology 119, 747–770. doi:10.1007/s00710-024-00879-w.'
ODIKH_DOI = '10.1134/S0016702923120030'
ODIKH_TABLE = f'https://link.springer.com/article/{ODIKH_DOI}/tables/3'
ODIKH_CITATION = 'Kostitsyn, Y.A., Tskhovrebova, A.R., Rass, I.T., Anosova, M.O. (2023), Sr–Nd Isotopic Evidence of a Heterogeneous Magmatic Source of Alkaline–Carbonatite Rocks of the Odikhincha Alkaline–Carbonatite Massif (Maimecha-Kotui Province, Siberia), doi:10.1134/S0016702923120030, Table 3.'
ALBERTA_SOURCE = 'https://ags.aer.ca/publications/all-publications/dig-2007-0008'
ALBERTA_FILE = 'https://static.ags.aer.ca/files/document/DIG/DIG_2007_0008.zip'
ALBERTA_CITATION = 'Eccles, D.R. (2008), Alberta Kimberlite Xenocryst Dataset, Alberta Energy Regulator / Alberta Geological Survey, DIG 2007-0008.'
ALBERTA_COUNTS = {'garnet': 897, 'clinopyroxene': 533, 'olivine': 791, 'phlogopite': 275, 'spinel': 870, 'ilmenite': 919}
ALBERTA_LICENSE = 'https://open.alberta.ca/licence'
PHASE = {'ol': 'olivine', 'opx': 'orthopyroxene', 'grt': 'garnet', 'garnet': 'garnet',
         'cpx': 'clinopyroxene', 'cpxa': 'clinopyroxene', 'cpxb': 'clinopyroxene',
         'WR': 'whole-rock'}
GROUP = {'olivine': 'olivine', 'orthopyroxene': 'pyroxene', 'clinopyroxene': 'pyroxene',
         'garnet': 'garnet', 'phlogopite': 'mica', 'calcite': 'carbonate',
         'spinel': 'spinel', 'ilmenite': 'oxide'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def raw(value):
    return '' if value is None else str(value)


def measure(field, unit, value, coord, header, *, token=None, extra=None):
    """No numerical imputation. Explicit '<n' is censored at n."""
    recognized = recognize_analyte(field)
    if recognized['canonical_field'] != field:
        raise ValueError(f'not a canonical field: {field!r}')
    token = raw(value) if token is None else token
    lexical = token.strip().replace('\u2009', '').replace('\u00a0', '').replace('\u202f', '')
    result = dict(field=field, unit=unit, raw_token=token, value=None, qualifier=None,
                  source_cell=coord, source_header=header)
    if lexical in ('', '-', '–', '—'):
        result['qualifier'] = 'missing'
    elif (m := re.fullmatch(r'<\s*(\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)', lexical)):
        result.update(qualifier='below_detection_limit', detection_limit=float(m[1]))
    else:
        try:
            number = float(lexical)
        except ValueError:
            result['qualifier'] = 'unresolved'
        else:
            if not math.isfinite(number):
                raise ValueError(f'nonfinite {coord}')
            result['value'] = number
    if extra:
        result['source_metadata'] = extra
    return result


def pack(out, slug, version, title, source, citation, records, source_sha, doi=None,
         license_id='CC-BY-4.0', license_url=CC, **metadata):
    records = list(records)
    ids = [r['source_record_id'] for r in records]
    if not ids or len(ids) != len(set(ids)) or any(not r['measurements'] for r in records):
        raise ValueError(f'{slug}: empty/duplicated records')
    if any(len({(m['field'], m['unit']) for m in r['measurements']}) != len(r['measurements']) for r in records):
        raise ValueError(f'{slug}: repeated field/unit')
    data = b''.join((json.dumps(r, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8') for r in records)
    manifest = dict(schema_version=1, dataset_id=slug, version=version, title=title,
                    source_url=source, license=license_id, license_url=license_url, citation=citation,
                    data_sha256=sha(data), redistributable=True,
                    source_metadata={"original_raw_sha256":source_sha, **metadata})
    if doi:
        manifest['doi'] = doi
    d = out / slug
    d.mkdir(parents=True, exist_ok=True)
    for name, content in [('manifest.json', (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()), ('analyses.ndjson', data)]:
        path = d / name
        if path.exists() and path.read_bytes() != content:
            raise ValueError(f'Will not overwrite a different existing pack: {path}')
        path.write_bytes(content)
    return dict(records=len(records), phases=dict(sorted(Counter(r['phase'] for r in records).items())),
                measurements=sum(len(r['measurements']) for r in records), sha256=sha(data))


def record(record_id, locator, original, phase, sample, method, rock, region, citation,
           doi, kind, measurements, metadata, domain='mineral'):
    r = dict(source_record_id=record_id, source_locator=locator, phase_original=original,
             phase=phase, sample=sample, method=method, rock=rock, region=region, reference_citation=citation,
             observation_kind=kind, measurements=measurements, source_metadata=metadata, domain=domain)
    if phase in GROUP:
        r['phase_group'] = GROUP[phase]
    if doi:
        r['reference_doi'] = doi
    return r


def xlsx_numeric_tokens(path):
    """Read the exact serialized numeric tokens in the verified workbook."""
    ns = {'x': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    result = {}
    with zipfile.ZipFile(path) as archive:
        for i in range(1, 5):
            xml = ET.fromstring(archive.read(f'xl/worksheets/sheet{i}.xml'))
            values = {}
            for cell in xml.findall('.//x:c', ns):
                if cell.find('x:f', ns) is not None:
                    # Formula cells must not be interpreted as measured data.
                    values[cell.attrib['r']] = None
                elif cell.attrib.get('t', 'n') == 'n' and (val := cell.find('x:v', ns)) is not None:
                    values[cell.attrib['r']] = val.text
            result[f'Table S{i}'] = values
    return result


def grib_cell(s, row, col, field, unit, header, tokens, extra=None):
    c = s.cell(row, col)
    if c.data_type == 'f':
        raise ValueError(f'Unexpected formula: {s.title}!{c.coordinate}')
    return measure(field, unit, c.value, f'{s.title}!{c.coordinate}', header,
                   token=tokens[s.title].get(c.coordinate, raw(c.value)), extra=extra)


def grib(source, out):
    source_sha = sha(source.read_bytes())
    if source_sha != GRIB_SHA:
        raise ValueError('Unrecognized Grib workbook; re-review layout and licence before staging')
    wb = openpyxl.load_workbook(source, data_only=False)
    tokens = xlsx_numeric_tokens(source)
    if wb.sheetnames != ['Table S1', 'Table S2', 'Table S3', 'Table S4']:
        raise ValueError('Unexpected Grib worksheet layout')
    s = wb['Table S1']
    majors, bulk, sample_info, absent = [], [], {}, []
    current = None
    headers = [s.cell(3, c).value for c in range(5, 17)]
    for row in range(5, 90):
        if s.cell(row, 1).value:
            current = s.cell(row, 1).value
            sample_info[current] = dict(rock=s.cell(row, 2).value, assemblage=[])
        if s.cell(row, 3).value:
            sample_info[current]['assemblage'].append(s.cell(row, 3).value)
        original = s.cell(row, 4).value
        if original not in PHASE:
            raise ValueError(f'unknown mineral in Table S1, row {row}: {original!r}')
        # Total iron reported as FeO, explicitly confirmed in Methods, no valence assigned.
        ms = [grib_cell(s,row,c,'FeOt' if h=='FeO' else h,'wt.%',h,tokens)
              for c,h in zip(range(5,17), headers)]
        next(m for m in ms if m['field']=='FeOt')['reported_fe_form'] = 'FeOt'
        if not any(m['value'] is not None or m['qualifier']=='below_detection_limit' for m in ms):
            absent.append(dict(sample=current, phase_original=original, source_cell=f'Table S1!D{row}'))
            continue
        meta = {'analysis_kind':'modal_reconstruction' if original == 'WR' else 'mineral_average',
                'source_file':GRIB_FILE, 'source_sha256':source_sha, 'source_sheet':s.title,
                'reported_mode_raw':raw(s.cell(row,18).value), 'reported_Mg_number_raw':raw(s.cell(row,17).value),
                'host':'kimberlite-hosted peridotite xenolith'}
        is_bulk = original == 'WR'
        rec = record(f'S1-r{row}',f'Table S1!A{row}:R{row}',original,PHASE[original], current,
            'modal reconstruction' if is_bulk else 'EPMA/WDS',sample_info[current]['rock'],
            'Grib, Arkhangelsk Diamondiferous Province, Russia',GRIB_CITATION,GRIB_DOI,
            'source_derived' if is_bulk else 'aggregate',ms,meta,'whole-rock' if is_bulk else 'mineral')
        (bulk if is_bulk else majors).append(rec)
    for r in majors + bulk:
        r['source_metadata']['assemblage'] = sample_info[r['sample']]['assemblage']
    s = wb['Table S2']
    trace = []
    for c in range(2,33):
        sample, original = s.cell(3,c).value,s.cell(4,c).value
        ms = []
        for row in range(5,39):
            header = s.cell(row,1).value
            recognized = recognize_analyte(header)
            if recognized['unit'] != 'ppm':
                raise ValueError(f'unexpected trace header {header!r}')
            ms.append(grib_cell(s,row,c,recognized['canonical_field'],'ppm',header,tokens))
        col = get_column_letter(c)
        trace.append(record(f'S2-{col}',f'Table S2!{col}3:{col}38',original,PHASE[original],sample,
             'LA-ICP-MS',sample_info[sample]['rock'],'Grib, Arkhangelsk Diamondiferous Province, Russia',
             GRIB_CITATION,GRIB_DOI,'aggregate',ms,
             {'analysis_kind':'trace_summary_one_column_per_sample_phase','source_file':GRIB_FILE,
              'source_sha256':source_sha,'source_sheet':s.title,'assemblage':sample_info[sample]['assemblage']}))
    s = wb['Table S4']
    aliquots=[]
    for c in range(2,19):
        sample=s.cell(3,c).value
        ms=[]
        for row in [6,8,10,12,14,16,18,20]:
            header=s.cell(row,1).value
            a=recognize_analyte(header)
            uncertainty=s.cell(row+1,c)
            ms.append(grib_cell(s,row,c,a['canonical_field'],a['unit'],header,tokens,
                {'reported_uncertainty_raw':raw(uncertainty.value),'uncertainty_source_cell':f'{s.title}!{uncertainty.coordinate}',
                 'uncertainty_header_raw':s.cell(row+1,1).value}))
        col=get_column_letter(c)
        aliquots.append(record(f'S4-{col}',f'Table S4!{col}3:{col}29','picked olivine','olivine',sample,
            'isotope dilution ICP-MS / Os isotope mass spectrometry',sample_info[sample]['rock'],
            'Grib, Arkhangelsk Diamondiferous Province, Russia', GRIB_CITATION, GRIB_DOI,'aggregate',ms,
            {'analysis_kind':'picked_olivine_aliquot','source_file':GRIB_FILE,'source_sha256':source_sha,
             'source_sheet':s.title,'aliquot_mass_g_raw':raw(s.cell(5,c).value),
             'reported_average_Mg_number_raw':raw(s.cell(4,c).value)}))
    if (len(majors),len(bulk),len(trace),len(aliquots),len(absent)) != (64,17,31,17,4):
        raise ValueError('Grib published counts mismatch')
    info={}
    for suffix,title,rs in [('mineral-averages','mineral major-element averages',majors),
                            ('whole-rock-derived','reconstructed whole-rock compositions',bulk),
                            ('mineral-trace','mineral trace-element summary',trace),
                            ('olivine-aliquots','picked olivine Re–Os and PGE aliquots',aliquots)]:
        slug='grib-smit-2025-'+suffix
        info[slug]=pack(out,slug,'2025-01-13',f'Grib – {title}',GRIB_FILE,GRIB_CITATION,rs,source_sha,GRIB_DOI,
            transformation='Source tables split by observation kind; source coordinates and original values retained.')
    # Separate provenance appendix is deliberately NOT a comparable reference pack.
    appendix = {'source_file':GRIB_FILE,'source_sha256':source_sha,'doi':GRIB_DOI,
        'excluded_empty_phase_rows':absent,'domain':'derived calculations only',
        's3_calculated_pt':[[raw(c.value) for c in row] for row in wb['Table S3'].iter_rows()],
        's4_nonmeasurement_reported_parameters':[[raw(c.value) for c in row] for row in wb['Table S4'].iter_rows(min_row=22)]}
    out.mkdir(parents=True,exist_ok=True)
    (out/'grib-calculations-not-for-reference-overlay.json').write_text(json.dumps(appendix,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return info


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables=[]; self.table=None; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='table' and self.table is None: self.table=[]
        elif self.table is not None:
            if tag=='tr': self.row=[]
            elif tag in ('td','th') and self.row is not None: self.cell=[]
    def handle_data(self,data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(''.join(self.cell).strip()); self.cell=None
        elif tag=='tr' and self.row is not None:
            self.table.append(self.row); self.row=None
        elif tag=='table' and self.table is not None:
            self.tables.append(self.table); self.table=None


def odikh(source,out):
    content=source.read_bytes(); source_sha=sha(content)
    parser=TableParser(); parser.feed(content.decode('utf-8'))
    matches=[t for t in parser.tables if t and t[0][:5]==['Sample','Rb, ppm','Sr, ppm','87Rb/86Sr','87Sr/86Sr']]
    if len(matches)!=1:
        raise ValueError('Expected exactly one Odikhincha Table 3 with isotope and concentration headers')
    records=[]; phase=None
    for i, row in enumerate(matches[0][1:], start=2):
        if not row: continue
        if row[0]=='Calcite grains:': phase='calcite'; continue
        if row[0]=='Phlogopite grains:': phase='phlogopite'; continue
        if len(row)!=6 or not row[0].startswith('Od-16-19-') or phase is None:
            raise ValueError(f'unexpected Table 3 row {i}')
        lab=row[0]
        part=re.fullmatch(r'(Od-16-19-Fl-\d+)\.\d+(?: L)?',lab)
        metadata={'analysis_kind':'individual_crystal_or_crystal_part','source_file':ODIKH_TABLE,
                  'source_sha256':source_sha,'grain_id':part[1] if part else lab,
                  'aliquot_label':lab,'washed_glacial_acetic_acid': lab.endswith(' L'),
                  'reported_error_convention':'last digits of isotope ratio (see published Table 3 note)',
                  'isotope_system_context':'Authors report disturbed Rb–Sr system; do not infer valid mineral isochron or initial Sr ratio.'}
        ms=[measure(f,u,v,f'Table 3!row {i}, col {j}',h,extra=(
                {'reported_uncertainty_raw':row[5],'uncertainty_source_cell':f'Table 3!row {i}, col 6',
                 'uncertainty_convention':'last stated digits'} if f=='87Sr/86Sr' else None))
            for j,(f,u,v,h) in enumerate(zip(['Rb','Sr','87Rb/86Sr','87Sr/86Sr'],['ppm','ppm','ratio','ratio'],
                     row[1:5],matches[0][0][1:5]),start=2)]
        if any(m['value'] is None for m in ms): raise ValueError(f'invalid numeric Table 3 row {i}')
        records.append(record(f'T3-{lab}',f'Table 3, published row {i}',phase+' grains',phase,'Od-16-19',
             'Rb–Sr isotope analysis','carbonatite','Odikhincha, Maimecha-Kotui Province, Siberia',
             ODIKH_CITATION,ODIKH_DOI,'measured',ms,metadata))
    counts=Counter(r['phase'] for r in records)
    if counts != {'calcite':5,'phlogopite':17}:
        raise ValueError(f'Odikhincha published counts mismatch: {counts}')
    slug='odikhincha-kostitsyn-2023-rb-sr'
    return {slug:pack(out,slug,'2023', 'Odikhincha – Rb–Sr isotope data of individual minerals',ODIKH_TABLE,
        ODIKH_CITATION,records,source_sha,ODIKH_DOI,
        transformation='Published table parsed; individual crystal and washed fraction identifiers preserved; no ages or initial isotope ratios calculated.')}


def alberta(source,layout,out,*,expected_counts=None):
    """Import a reviewed explicit workbook layout; cannot infer undocumented columns or units."""
    with ExitStack() as books:
        return _alberta(source, layout, out, expected_counts=expected_counts, books=books)


def _alberta(source, layout, out, *, expected_counts, books):
    actual=sha(source.read_bytes())
    if actual != layout['source_sha256']: raise ValueError('Alberta source SHA does not match reviewed layout')
    if source.suffix.lower()=='.xlsx':
        book=openpyxl.load_workbook(source,data_only=False,read_only=True)
        books.callback(book.close)
        def rows(sheet):
            return list(book[sheet].values)
        sheet_names=book.sheetnames
    elif source.suffix.lower()=='.xls':
        if layout.get('reviewed_no_formula_measurements') is not True:
            raise ValueError('XLS requires review that measurement cells are reported numbers, not formula caches')
        import xlrd
        book=xlrd.open_workbook(source)
        books.callback(book.release_resources)
        def rows(sheet):
            s=book.sheet_by_name(sheet)
            return [s.row_values(i) for i in range(s.nrows)]
        sheet_names=book.sheet_names()
    else:
        raise ValueError('Extract the official workbook locally; only XLSX/XLS are supported')
    records=[]
    for spec in layout['sheets']:
        sheet=spec['name']
        if sheet not in sheet_names: raise ValueError(f'reviewed sheet absent: {sheet}')
        data=rows(sheet)
        headers=[raw(v) for v in data[spec['header_row']-1]]
        # Mapping is indexed by exact source header; duplicate names are ambiguous.
        cols=spec['columns']
        required=[cols['phase'],cols['sample'],cols['grain']]+[m['header'] for m in spec['measurements']]
        for h in required:
            if headers.count(h)!=1: raise ValueError(f'missing/duplicated reviewed column: {sheet} {h}')
        if len(required)!=len(set(required)): raise ValueError('overlapping review mapping')
        for i, cells in enumerate(data[spec['first_data_row']-1:spec['last_data_row']],start=spec['first_data_row']):
            def val(h):
                n=headers.index(h)
                return cells[n] if n<len(cells) else None
            original=raw(val(cols['phase']))
            if original not in spec['phase_map']: raise ValueError(f'unmapped Alberta phase in {sheet}:{i}: {original!r}')
            phase=spec['phase_map'][original]
            sample,grain=raw(val(cols['sample'])),raw(val(cols['grain']))
            if not sample.strip() or not grain.strip(): raise ValueError(f'blank identity in {sheet}:{i}')
            ms=[]
            for m in spec['measurements']:
                v=val(m['header'])
                if isinstance(v,str) and v.startswith('='): raise ValueError('Excel formula syntax cannot be a measured value')
                ms.append(measure(m['field'],m['unit'],v,f'{sheet}!{get_column_letter(headers.index(m["header"])+1)}{i}',m['header']))
            if not any(m['value'] is not None or m['qualifier']=='below_detection_limit' for m in ms):
                raise ValueError(f'no reported analyses in {sheet}:{i}')
            records.append(record(f'{sheet}-row-{i}',f'{sheet}, row {i}',original,phase,sample,'EPMA',
                'kimberlite/ultrabasic host (see source)', 'Northern Alberta kimberlite province, Canada',
                ALBERTA_CITATION,None,'measured',ms,
                {'analysis_kind':'xenocryst','grain_id_original':grain,'source_sha256':actual,
                 'source_file':ALBERTA_FILE,'source_metadata_note':'Phase and units mapped using explicitly reviewed workbook headers'}))
    counts=Counter(r['phase'] for r in records)
    if counts != (ALBERTA_COUNTS if expected_counts is None else expected_counts):
        raise ValueError(f'Alberta published counts mismatch: {dict(counts)}; no partial pack')
    slug='alberta-kimberlite-xenocryst-2008'
    return {slug:pack(out,slug,'DIG 2007-0008 (2008-11-18)','Alberta kimberlite xenocrysts',ALBERTA_SOURCE,
      ALBERTA_CITATION,records,actual,license_id='OGL-Alberta',license_url=ALBERTA_LICENSE,
      official_metadata='https://open.canada.ca/data/en/dataset/b68bdb78-2a21-425d-9dba-653d25749a47',
      transformation='Explicit reviewed field mapping; source sample and grain IDs retained.')}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_type',choices=['grib','odikhincha','alberta'])
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--output-dir',required=True,type=Path)
    parser.add_argument('--layout',type=Path,help='Reviewed Alberta layout JSON, including SHA-256')
    args=parser.parse_args()
    if args.source_type=='alberta':
        if args.layout is None: parser.error('Alberta requires a reviewed --layout')
        result=alberta(args.source,json.loads(args.layout.read_text(encoding='utf-8')),args.output_dir)
    elif args.source_type=='grib': result=grib(args.source,args.output_dir)
    else: result=odikh(args.source,args.output_dir)
    print(json.dumps(result,ensure_ascii=False,indent=2,sort_keys=True))


if __name__=='__main__': main()
