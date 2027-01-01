#!/usr/bin/env python3
"""Offline, conservative staging of licensed mineral-chemistry snapshots.

Never downloads, guesses phase species, normalizes compositions, updates the
project db or replaces an existing pack. The original source is copied byte
for byte into the staged pack; its checksum and the NDJSON checksum are recorded.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys

# Follow the existing scientific dictionary; no separate chemistry aliases.
if str(Path(__file__).resolve().parents[1] / 'src') not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from petrolab.analyte_dictionary import COMPONENTS, ELEMENTS, recognize_analyte

PANGAEA_DOI = '10.1594/PANGAEA.772275'
PANGAEA_PAPER = '10.1093/petroj/39.9.1577'
PANGAEA_RAW = '0005c22de28f6d95457d07ceb5bb883050251150bf43926db0d020030cdd0c00'
# Additional individually verified original PANGAEA files (hash, phase, sample
# domain, count). Data series 772276 shares a study and samples across phases.
PANGAEA_EXTRA = {
    '772267': ('11c59c49b8d55b684e25a4590035b024a3e20c627fae7cb2e25f04b7698cabe4', 'olivine', 'olivine', 32, 'A1'),
    '772268': ('279b55b3cf637c5217ba23cdba9f39c8fcf8a611cf546530c6ed2871aaa7e527', 'orthopyroxene', 'pyroxene', 32, 'A2'),
    '772269': ('2a632ebb48c97c6370d68713ae5ddbb4129a92bc8a41589df1cd1b951b24a5de', 'clinopyroxene', 'pyroxene', 32, 'A3'),
    '772272': ('1a338408fa3d2d797dcc7ce8e1ce15aaeb73d9aeb5481de820e61f7fa2f511ac', 'spinel', 'spinel', 32, 'A4'),
    '772274': ('20b75706ea3c806f063cdd08248cf40a1db1b6d66f2e857eea775cbd49576552', 'amphibole', 'amphibole', 11, 'A5'),
    '786631': ('98b25470dcc3a0a452c2973a3e5e03587c5ebeabd56fe788d6d62bc0df8af027', 'garnet', 'garnet', 16, '2-5'),
    '904648': ('fb3466666b871508a34d63353c2809d0bd6ec506c0271f298c05373e3c010d4f', 'garnet', 'garnet', 18, 'A2a'),
}

GEOROC_COLLECTION = '10.25625/SGFTFN'
GEOROC_FILES = {
    'mica': ('MICA', 'PKXZKM'),
    'amphibole': ('AMPHIBOLES', 'QN6PRT'),
    'garnet': ('GARNETS', 'YRWA7J'),
    'perovskite': ('PEROVSKITES', 'JFSEFH'),
    'zircon': ('ZIRCONS', 'KJ5FHE'),
    'clinopyroxene': ('CLINOPYROXENES', 'KPTLIE'),
    'orthopyroxene': ('ORTHOPYROXENES', 'RWKB3R'),
    'pyroxene': ('PYROXENES', 'XIVDDX'),
    'olivine': ('OLIVINES', 'RQ7WNU'),
    'spinel': ('SPINELS', 'UUQOGI'),
    'ilmenite': ('ILMENITES', '11MQXF'),
    'apatite': ('APATITES', '7CYN6P'),
    'carbonate': ('CARBONATES', 'ZLEUVH'),
    'feldspar': ('FELDSPARS', 'MMNLH0'),
    'feldspathoid': ('FELDSPATHOIDES', 'SVBJ7F'),
    'titanite': ('TITANITES', 'S9HSLL'),
}
NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?'


def _digest(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _manifest(dataset_id: str, version: str, title: str, doi: str,
              license_id: str, license_url: str, citation: str) -> dict:
    return {'schema_version': 1, 'dataset_id': dataset_id, 'version': version,
            'title': title, 'source_url': f'https://doi.org/{doi}', 'doi': doi,
            'license': license_id, 'license_url': license_url,
            'citation': citation, 'redistributable': True}


def parse_measurement(field: str, unit: str, raw: str, header: str,
                      cell: str, *, kind: str = 'measured',
                      strip_reference_marker: bool = False) -> dict:
    """Keep raw text and source coordinate even if a number is not usable."""
    m = {'field': field, 'unit': unit, 'raw_token': raw,
         'value': None, 'qualifier': None, 'source_cell': cell,
         'source_header': header}
    if kind != 'measured':
        m['value_kind'] = kind
    if field in ('FeO', 'Fe2O3', 'FeOt', 'Fe2O3t', 'Fe'):
        m['reported_fe_form'] = field
    token = raw.strip()
    if strip_reference_marker:
        # GEOROC cells may have a bracketed numeric bibliography marker.
        # Only one reference token at a boundary is parsed; the raw cell stays
        # untouched. Other compound/ambiguous cells are unresolved.
        ref = re.fullmatch(r'\[(\d+)\]\s*(.+)', token)
        suffix = re.fullmatch(r'(.+?)\s*\[(\d+)\]', token)
        if suffix and not ref:
            token = suffix[1].strip()
            m['source_metadata'] = {'reference_marker': suffix[2]}
    if not token:
        m['qualifier'] = 'missing'
    elif re.fullmatch(r'not applicable', token, re.I):
        m['qualifier'] = 'not_applicable'
    elif re.fullmatch(r'(?:b\.?\s*d\.?|<\s*(?:dl|mdl|lod|по)|belowlod)', token, re.I):
        m['qualifier'] = 'below_detection_limit'
    elif limit := re.fullmatch(r'<\s*(' + NUMBER + r')', token):
        val = float(limit[1])
        if math.isfinite(val) and val >= 0:
            m.update(qualifier='below_detection_limit', detection_limit=val)
        else:
            m['qualifier'] = 'unresolved'
    elif re.fullmatch(NUMBER, token):
        val = float(token)
        if math.isfinite(val) and val >= 0:
            m['value'] = val
        else:
            m['qualifier'] = 'unresolved'
    else:
        m['qualifier'] = 'unresolved'
    return m


def _read_table(text: str, delimiter: str):
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
    headers = next(reader)
    if not headers:
        raise ValueError('Missing source headers')
    for row_number, row in enumerate(reader, 2):
        if not any(x.strip() for x in row):
            continue
        if len(row) != len(headers):
            raise ValueError(f'Source table row {row_number}: {len(row)} cells != {len(headers)} headers')
        yield row_number, headers, row


def stage_pangaea(raw: bytes):
    # Dataset-specific published schema and checksum pinned; revised bytes need
    # explicit review rather than silently masquerading as this source version.
    if _digest(raw) != PANGAEA_RAW:
        raise ValueError('PANGAEA 772275 bytes differ from verified source; review before relabeling')
    text = raw.decode('utf-8-sig')
    _, body = text.split('*/\n', 1)
    expected = ('Sample label', 'Rock', 'Sample comment', 'SiO2 [%]', 'TiO2 [%]',
                'Al2O3 [%]', 'Cr2O3 [%]', 'FeO [%]', 'MnO [%]', 'MgO [%]',
                'CaO [%]', 'Na2O [%]', 'K2O [%]', 'Total [%]', 'Mg#')
    manifest = _manifest('pangaea-772275', '1998-table-a6-published-2012-01-04',
                         '(Table A6) Geochemistry of phlogopite of ODP Leg 125 peridotites',
                         PANGAEA_DOI, 'CC-BY-3.0', 'https://creativecommons.org/licenses/by/3.0/',
                         'Parkinson, Ian J; Pearce, Julian A (1998): (Table A6) Geochemistry of phlogopite of ODP Leg 125 peridotites [dataset]. PANGAEA. https://doi.org/10.1594/PANGAEA.772275')
    manifest['source_metadata'] = {
        'original_download_url': 'https://doi.pangaea.de/10.1594/PANGAEA.772275?format=textfile',
        'source_publication_doi': PANGAEA_PAPER,
        'scope': 'five reported analyses of two grains in one dunite sample; not an independent regional distribution',
        'change_description': 'Copied raw source, parsed source cells and qualifiers; no recalculation or normalization',
        'unit_basis': 'Paper Table A6 and text report oxide mass percent and mg-number on 0–1 scale; source metadata identifies total iron expressed as FeO.'}
    records = []
    for n, headers, row in _read_table(body, '\t'):
        if tuple(headers) != expected:
            raise ValueError('Unexpected PANGAEA Table A6 schema')
        measurements = []
        for i in range(3, len(headers)):
            h = headers[i]
            field = h.removesuffix(' [%]')
            if field == 'FeO':
                field = 'FeOt' # Source description explicitly says total Fe as FeO.
            unit = 'ratio' if field == 'Mg#' else 'wt.%'
            measurements.append(parse_measurement(field, unit, row[i], h,
                f'Table A6 row {n}, column {i+1}', kind='source_derived' if field in ('Total', 'Mg#') else 'measured'))
        records.append({'source_record_id': f'pangaea:772275:{n-1}',
            'source_locator': f'Table A6 row {n} (including header)',
            'phase_original': 'phlogopite', 'phase': 'phlogopite', 'phase_group': 'mica',
            'rock': row[1], 'sample': row[0], 'region': 'Izu–Bonin–Mariana forearc / Conical Seamount',
            'method': 'EPMA', 'reference_doi': PANGAEA_DOI,
            'reference_citation': manifest['citation'],
            'source_metadata': {'analysis_position': row[2], 'publication_doi': PANGAEA_PAPER,
                                'location_latitude': 19.5125, 'location_longitude': 146.696,
                                'original_table_row_number': n, 'original_sample_comment': row[2]},
            'measurements': measurements})
    if len(records) != 5:
        raise ValueError('Expected exactly five published analyses')
    return manifest, records


def stage_pangaea_additional(raw: bytes):
    """Seven verified phase tables, recognized by exact original SHA-256."""
    if _digest(raw) == PANGAEA_RAW:
        return stage_pangaea(raw)
    source_id = next((key for key,v in PANGAEA_EXTRA.items() if v[0] == _digest(raw)), None)
    if source_id is None:
        raise ValueError('Unrecognized PANGAEA bytes; inspect original metadata and confirm schema first')
    _, phase, group, expected_count, table = PANGAEA_EXTRA[source_id]
    head, body = raw.decode('utf-8-sig').split('*/\n', 1)
    doc = head.splitlines()
    license4 = source_id == '904648'
    license_id, license_url = ('CC-BY-4.0','https://creativecommons.org/licenses/by/4.0/') if license4 else ('CC-BY-3.0','https://creativecommons.org/licenses/by/3.0/')
    doi = f'10.1594/PANGAEA.{source_id}'
    original_citation = next(line.split('\t',1)[1] for line in doc if line.startswith('Citation:')).strip().rstrip(',')
    title = re.search(r'\(Table .+?\) .+?(?= \[dataset\])', original_citation)[0]
    publication_doi = PANGAEA_PAPER if source_id.startswith('7722') else {'786631':'10.1134/S0024490206030047','904648':'10.1016/j.lithos.2017.06.025'}[source_id]
    manifest = _manifest(f'pangaea-{source_id}', 'verified-snapshot-2027-01-01', title, doi,
                         license_id, license_url, original_citation)
    context = 'Izu–Bonin–Mariana forearc' if source_id.startswith('7722') else {'786631':'Sikhote-Alin accretionary complexes (detrital garnet)','904648':'Central Alps, Barrovian metamorphic sequence'}[source_id]
    method = 'EPMA' if source_id.startswith('7722') else {'786631':'X-ray microprobe','904648':'SEM-EDS'}[source_id]
    manifest['source_metadata'] = {'original_download_url': f'https://doi.pangaea.de/{doi}?format=textfile',
        'source_publication_doi': publication_doi,
        'scope': 'published point analyses; multiple analyses may be from one grain or sample',
        'overlap_warning': 'Analyses of different phases from ODP dataset series 772276 share samples and publication; cross-source compilation may also duplicate observations.',
        'change_description':'No normalization or new formulas. Numeric oxide/element tokens preserved; source-derived values separated; unmodeled derived columns retained as raw metadata.'}
    if source_id == '904648':
        manifest['source_metadata']['qualifier_basis'] = 'Original dataset metadata: #0 / #0.00 = b.d. for TiO2, Na2O, K2O and P2O5. No numeric limit provided.'
    if source_id == '772272':
        manifest['source_metadata']['iron_note'] = 'Article analysis section describes calculated and corrected ferric iron component for spinel. FeO/Fe2O3 columns retained as source-derived, not separately measured valences.'
    records = []
    for n, headers, row in _read_table(body, '\t'):
        cols = dict(zip(headers,row))
        phase_raw = cols.get('Mineral',phase)
        measurements, metadata = [], {}
        for i, (h,raw_token) in enumerate(zip(headers,row), 1):
            base = h.removesuffix(' [%]')
            field = 'Total' if h == 'Sum [%]' else base
            unit = 'wt.%' if h.endswith(' [%]') else None
            kind = 'source_derived' if field == 'Total' else 'measured'
            if h in ('Mg#','Cr#'):
                # The article discusses indices on the atomic fraction scale.
                field, unit, kind = h,'ratio','source_derived'
            if field == 'FeO' and source_id != '772272':
                field = 'FeOt' # Explicit total-Fe metadata in all these tables.
            if source_id == '772272' and field in ('FeO','Fe2O3'):
                kind = 'source_derived'
            if (field in COMPONENTS + ELEMENTS and unit == 'wt.%') or h in ('Mg#','Cr#'):
                m = parse_measurement(field, unit, raw_token, h, f'Table {table} row {n}, column {i}', kind=kind)
                if source_id == '904648' and field in ('TiO2','Na2O','K2O','P2O5') and re.fullmatch(r'#0(?:\.0+)?', raw_token):
                    m['qualifier'] = 'below_detection_limit'
                measurements.append(m)
            elif raw_token:
                metadata[h] = raw_token
        if not measurements:
            raise ValueError(f'Table {table} row {n}: expected concentration columns')
        rec = {'source_record_id': f'pangaea:{source_id}:{n-1}', 'source_locator': f'Table {table} row {n} (including header)',
               'phase_original': phase_raw, 'phase': phase_raw.casefold(), 'phase_group': group,
               'sample': cols.get('Sample label') or cols['Event'], 'region': context, 'method': method,
               'reference_doi': doi, 'reference_citation': original_citation,
               'source_metadata': {'publication_doi': publication_doi, 'original_table_row_number': n,
                                   'unmodeled_raw_cells': metadata}, 'measurements': measurements}
        if 'Rock' in cols and cols['Rock']:
            rec['rock'] = cols['Rock']
        records.append(rec)
    if len(records) != expected_count:
        raise ValueError(f'Expected {expected_count} original analyses, read {len(records)}')
    return manifest, records


def _map_georoc_header(header: str):
    # Explicit weight-/ppm-/ppb headers only, not unnamed percent, ratio or
    # site-calculated columns. Original dictionary decides chemical field.
    recognized = recognize_analyte(header)
    field, unit = recognized['canonical_field'], recognized['unit']
    if field in COMPONENTS + ELEMENTS and unit in ('wt.%', 'ppm', 'ppb'):
        return field, unit
    return None


def _georoc_text(token: str):
    """Remove only GEOROC's bracketed bibliography IDs from display text."""
    return re.sub(r'\[([0-9]+)\]', '', token).strip()


def _georoc_references(text):
    refs = {}
    in_refs = False
    for line in text.splitlines():
        if line.strip().startswith('References:'):
            in_refs = True
            continue
        if in_refs:
            match = re.match(r'^\s*"?\[(\d+)\]\s+(.+?)"?\s*$', line)
            if match:
                refs[match[1]] = match[2]
    return refs


def _georoc_body(text):
    # Files document a footer beginning `Abbreviations` or `References:`;
    # trailing comma (unnamed empty final column) is normal. Fail on any
    # other malformed row; do not silently eat chemical data.
    return '\n'.join(line for line in _take_georoc_table_lines(text.splitlines()))


def _take_georoc_table_lines(lines):
    for line in lines:
        if line.strip().startswith(('Abbreviations', 'References:')):
            break
        yield line


def stage_georoc(raw: bytes, group: str, source_filename: str, *, encoding: str):
    """Stage the 2024-12 GEOROC phase CSV if its schema matches.

    This is a conservative adapter for the documented header conventions.
    Large official contents remain pending live validation; failures are errors,
    never fabricated rows. A local file controls the actual source bytes.
    """
    basename, suffix = GEOROC_FILES[group]
    expected = f'2024-12-SGFTFN_{basename}.csv'
    if source_filename != expected:
        raise ValueError(f'Expected the archived source filename {expected}; inspect revisions separately')
    doi = f'{GEOROC_COLLECTION}/{suffix}'
    manifest = _manifest(f'georoc-2024-12-{group}', '2024-12-01',
        f'GEOROC Compilation: Minerals – {basename.lower()}', doi, 'CC-BY-SA-4.0',
        'https://creativecommons.org/licenses/by-sa/4.0/',
        f'DIGIS Team (2024). GEOROC Compilation: Minerals. {expected}. https://doi.org/{doi}')
    manifest['source_metadata'] = {'collection_doi': GEOROC_COLLECTION,
        'change_description': 'Original CSV copied; explicit concentration fields tokenized; unknown headers and values preserved as source metadata',
        'validation_status': 'adapter_contract_tested; large archive not yet live-validated',
        'overlap_warning': 'ESMD-Garnet, EarthChem/PetDB and MIST may republish GEOROC records; do not combine as independent population.'}
    records = []
    skipped = []
    text = raw.decode(encoding)
    references = _georoc_references(text)
    for n, headers, row in _read_table(_georoc_body(text), ','):
        if headers[-1].strip() == '':
            if row[-1].strip():
                raise ValueError(f'GEOROC row {n}: data in unnamed final column')
            headers, row = headers[:-1], row[:-1]
        cols = {key: i for i,h in enumerate(headers) if (key := h.strip().upper())}
        if 'MINERAL' not in cols:
            raise ValueError('GEOROC MINERAL provenance header not found; source schema unverified')
        critical = ('MINERAL', 'MATERIAL', 'ANALYZED MATERIAL', 'SAMPLE NAME', 'UNIQUE_ID', 'CITATIONS')
        if any(sum(h.strip().upper() == key for h in headers) > 1 for key in critical):
            raise ValueError('Duplicate source identity headers: explicit resolution required')
        phase_raw = row[cols['MINERAL']]
        phase = _georoc_text(phase_raw)
        material_column = cols.get('MATERIAL', cols.get('ANALYZED MATERIAL'))
        material = _georoc_text(row[material_column]) if material_column is not None else ''
        # Group membership alone is not evidence that a row is a true measured mineral.
        if not phase or material.casefold() not in ('min','mineral','minerals'):
            skipped.append({'source_row': n, 'reason': 'mineral phase/material undefined or non-mineral'})
            continue
        measurements = []
        fields = [_map_georoc_header(h) for h in headers]
        if not any(fields):
            raise ValueError('No explicitly unit-labelled concentration fields found; verify official GEOROC CSV schema')
        # Duplicate analytes remain separate source cells. The core marks the
        # axis ambiguous and never averages or picks a first value.
        for i, parsed in enumerate(fields):
            if parsed:
                field, unit = parsed
                if row[i].strip():
                    measurement = parse_measurement(field, unit, row[i], headers[i],
                        f'CSV row {n}, column {i+1}', kind='source_derived' if field == 'Total' else 'measured',
                        strip_reference_marker=True)
                    markers = re.findall(r'\[(\d+)\]', row[i])
                    if markers:
                        measurement.setdefault('source_metadata', {})['references'] = {mid: references.get(mid) for mid in markers}
                    measurements.append(measurement)
        if not any(m['value'] is not None or m['qualifier'] == 'below_detection_limit' for m in measurements):
            skipped.append({'source_row': n, 'reason': 'no resolved numeric/censored concentration'})
            continue
        def get(*names):
            return next((_georoc_text(row[cols[h]]) for h in names if h in cols and _georoc_text(row[cols[h]])), None)
        markers = sorted(set(mid for token in row for mid in re.findall(r'\[(\d+)\]', token)))
        original_bibliography = {mid: references.get(mid) for mid in markers}
        rec = {'source_record_id': f'{basename.lower()}:{n-1}', 'source_locator': f'{expected}: table row {n}',
               'phase_original': phase_raw, 'phase': phase.casefold(), 'phase_group': 'pyroxene' if group in ('clinopyroxene','orthopyroxene','pyroxene') else group,
               'reference_doi': doi, 'reference_citation': manifest['citation'],
               'source_metadata': {'georoc_unique_id': get('UNIQUE_ID','UNIQUE ID'),
                  'source_file': expected, 'source_row': n, 'original_bibliography': original_bibliography,
                  'raw_non_measurement_cells': [[h,v] for h,v,m in zip(headers,row,fields) if not m and v]},
               'measurements': measurements}
        for dest, candidate in [('sample', get('SAMPLE NAME','SAMPLE_NAME')), ('region', get('LOCATION','REGION')),
                ('rock', get('ROCK NAME','ROCK_NAME')), ('method', get('ANALYTICAL METHOD','METHOD'))]:
            if candidate:
                rec[dest] = candidate
        records.append(rec)
    if not records:
        raise ValueError('No valid mineral rows in this input; no pack written')
    manifest['source_metadata'].update(skipped_count=len(skipped), skipped_rows=skipped, references_in_source=len(references))
    return manifest, records


def stage_esmd_garnet(raw: bytes, filename: str, column_map: dict):
    """Explicit-manifest path for a locally obtained, reviewed ESMD release.

    This is not a verified automatic schema for the currently unreachable
    ESMD download. A curator must provide exact release hash, column headers,
    units, value kinds, and source identity. No formula cache is accepted.
    """
    if column_map.get('source_sha256') != _digest(raw):
        raise ValueError('ESMD input differs from reviewed file hash')
    if column_map.get('source_doi') != '10.48484/camh-xy98':
        raise ValueError('ESMD mapping must identify the published dataset DOI')
    if not column_map.get('reviewed_release') or column_map.get('license') != 'CC-BY-4.0':
        raise ValueError('Review the original ESMD release and its license before staging')
    release = str(column_map['reviewed_release'])
    mappings = column_map.get('measurements')
    identity = column_map.get('identity', {})
    if not isinstance(mappings, list) or not mappings or not identity.get('project_id'):
        raise ValueError('ESMD map must specify Project ID and explicit analyte columns')
    seen_headers = set()
    known = COMPONENTS + ELEMENTS
    for m in mappings:
        field, unit, kind = m.get('field'), m.get('unit'), m.get('value_kind')
        if m.get('header') in seen_headers or not m.get('header'):
            raise ValueError('ESMD mappings require unique original headers')
        seen_headers.add(m['header'])
        if field not in known or unit not in ('wt.%','ppm','ppb') or kind not in ('measured','source_derived','unknown'):
            raise ValueError(f'Explicit canonical field, concentration unit and value kind required: {m}')
        if field == 'Total' and kind == 'measured':
            raise ValueError('Published total is source_derived, not a component measurement')
        if field in ('FeO','Fe2O3') and kind == 'measured':
            raise ValueError('ESMD has ambiguous original Fe valences; explicitly use source_derived/unknown or verified total Fe form')
    header_row = column_map.get('header_row', 1)
    if not isinstance(header_row,int) or header_row < 1:
        raise ValueError('Invalid ESMD header row')
    if filename.lower().endswith('.csv'):
        rows = list(csv.reader(io.StringIO(raw.decode(column_map.get('encoding','utf-8-sig')),newline=''), strict=True))
        source_sheet = 'CSV'
    elif filename.lower().endswith('.xlsx'):
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
        try:
            source_sheet = column_map['sheet']
            rows = [[str(v) if v is not None else '' for v in values] for values in workbook[source_sheet].values]
        finally:
            workbook.close()
    else:
        raise ValueError('ESMD staging requires a local CSV or XLSX, not an archived or guessed file')
    if len(rows) < header_row:
        raise ValueError('ESMD header row not present')
    headers = rows[header_row-1]
    required = {m['header'] for m in mappings} | set(identity.values())
    if any(headers.count(header) != 1 for header in required):
        raise ValueError('Reviewed ESMD columns missing or ambiguous; no pack written')
    idx = {header:headers.index(header) for header in required}
    manifest = _manifest('esmd-garnet', release, 'Evolutionary System of Mineralogy Database: garnet chemical analyses',
        '10.48484/camh-xy98','CC-BY-4.0','https://creativecommons.org/licenses/by/4.0/',
        'Chiama et al. (2022), ESMD–Garnet Dataset. DOI: 10.48484/camh-xy98; methods: https://doi.org/10.5194/essd-15-4235-2023')
    manifest['source_metadata'] = {'validation_status':'explicit_local_mapping; official 2022 data file not downloaded or end-to-end checked',
        'reviewed_source_map': column_map,
        'overlap_warning':'95,650 authors-reported analyses include 47,591 GEOROC, 13,639 PetDB and thousands of correlated grain points; no dedup or independent population count assumed.',
        'change_description':'No source normalization or formula cache substitution; original workbook byte content and physical cells preserved.'}
    records = []
    for n,row in enumerate(rows[header_row:],header_row+1):
        if not any(row):
            continue
        if len(row) != len(headers):
            raise ValueError(f'ESMD row {n}: malformed source row')
        def get(name):
            return row[idx[identity[name]]] if identity.get(name) else ''
        project_id = get('project_id').strip()
        if not project_id or project_id.startswith('='):
            raise ValueError(f'ESMD row {n}: missing or formula Project ID')
        ms=[]
        for m in mappings:
            h=m['header']; token=row[idx[h]]
            ms.append(parse_measurement(m['field'],m['unit'],token,h,f'{source_sheet} row {n}, column {idx[h]+1}',kind=m['value_kind']))
        phase = get('phase') or 'garnet'
        rec = {'source_record_id': f'esmd:{project_id}', 'source_locator':f'{filename}/{source_sheet} row {n}',
               'phase_original':phase,'phase':phase.casefold(),'phase_group':'garnet',
               'reference_doi':'10.48484/camh-xy98','reference_citation':manifest['citation'],
               'source_metadata':{'source_project_id':project_id,'unmapped_raw_cells':[[h,v] for h,v in zip(headers,row) if h not in seen_headers and v]},
               'measurements':ms}
        for key in ('sample','rock','region','method'):
            if val:=get(key):rec[key]=val
        records.append(rec)
    if not records:
        raise ValueError('No ESMD rows')
    return manifest,records


def write_pack(output: Path, raw: bytes, raw_name: str, manifest: dict, records: list[dict]):
    if Path(raw_name).name != raw_name:
        raise ValueError('Original source path must be a basename')
    if not records:
        raise ValueError('Empty reference pack')
    if len({r['source_record_id'] for r in records}) != len(records):
        raise ValueError('Repeated source record id')
    data = b''.join((json.dumps(r, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')) + '\n').encode('utf-8') for r in records)
    manifest = dict(manifest, data_sha256=_digest(data), raw_sha256=_digest(raw), raw_filename=raw_name)
    metadata = dict(manifest.get('source_metadata', {}))
    counts = Counter(m['qualifier'] or 'numeric' for r in records for m in r['measurements'])
    metadata['validation_counts'] = {'analyses': len(records), 'qualifiers': dict(counts)}
    manifest['source_metadata'] = metadata
    output.mkdir(parents=False, exist_ok=False)
    (output / 'raw').mkdir()
    (output / 'raw' / raw_name).write_bytes(raw)
    (output / 'analyses.ndjson').write_bytes(data)
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    return metadata['validation_counts']


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--adapter', required=True, choices=('pangaea-772275', 'pangaea-minerals', 'georoc-2024-12', 'esmd-garnet'))
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True, help='New directory; existing pack is never overwritten')
    p.add_argument('--group', choices=tuple(GEOROC_FILES))
    p.add_argument('--column-map', type=Path, help='Reviewed ESMD source/column map JSON')
    p.add_argument('--encoding', default='utf-8-sig', choices=('utf-8','utf-8-sig','cp1252','iso-8859-1'))
    args = p.parse_args(argv)
    raw = args.input.read_bytes()
    try:
        if args.adapter == 'pangaea-772275':
            manifest, records = stage_pangaea(raw)
        elif args.adapter == 'pangaea-minerals':
            manifest, records = stage_pangaea_additional(raw)
        elif args.adapter == 'esmd-garnet':
            if not args.column_map:
                p.error('--column-map is required for ESMD input')
            manifest, records = stage_esmd_garnet(raw, args.input.name, json.loads(args.column_map.read_text(encoding='utf-8')))
        else:
            if not args.group:
                p.error('--group is required for GEOROC input')
            manifest, records = stage_georoc(raw, args.group, args.input.name, encoding=args.encoding)
        print(json.dumps(write_pack(args.output, raw, args.input.name, manifest, records), ensure_ascii=False))
    except (ValueError, UnicodeError, csv.Error, OSError) as exc:
        p.error(str(exc))

if __name__ == '__main__':
    main()
