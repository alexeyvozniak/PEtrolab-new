"""Stage published Diavik EPMA / LA-ICP-MS sample averages; no spectra-to-H2O inference."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

import openpyxl
from openpyxl.utils import get_column_letter

if __package__:
    from .stage_specialized_reference import measure, record, pack, sha, raw
else:
    from stage_specialized_reference import measure, record, pack, sha, raw

DOI = '10.1594/PANGAEA.975214'
PANGAEA = 'https://download.pangaea.de/dataset/975214/files/'
CITATION = ('Gose, Jürgen; Schmädicke, Esther; Stachel, Thomas (2025): Water in eclogite and '
            'pyroxenite xenoliths from the bottom 100 km of the Slave Craton (Canada) mantle root [dataset]. '
            'PANGAEA, https://doi.org/10.1594/PANGAEA.975214')
ARTICLE = '10.1029/2024GC011922'
REGION = 'Diavik Diamond Mine, Paleogene Lac de Gras kimberlite field, Slave Craton, Canada'
FILES = {
    'DDM_-_Campaign_Data.xlsx':'57819c24f406b2119b1f2c4a65d895b4aa43cba466a13b1648449c1cd1ec4d35',
    'DDM_-_Microprobe_analyses.xlsx':'c5638f7bfa9dc524ed5f7448cb6663d2be443e0f89a94c382d4f67f68c28baf6',
    'DDM_-_ICP-MS_analyses.xlsx':'e956c9a71b5b4e02a45ded1499c47d84b38bf159e4527b3c000864ad97d3e6b2',
    'DDM_-_FTIR_spectra_total_absorbances.xlsx':'f6e9e80796479d87425a4876dda3d57855eb8d984c8a55ddeea525f94f917045',
}
MAJOR_HEADERS = ('SiO2','TiO2','Al2O3','Cr2O3','FeO','MnO','MgO','NiO','ZnO','CaO','Na2O','K2O','Total')
TRACE_HEADERS = tuple('Li Be Na P K Sc Ti V Cr Mn Co Ni Cu Zn Ga Ge Rb Sr Y Zr Nb Ba La Ce Pr Nd Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta Pb Th U'.split())


def source_tokens(path, sheets):
    ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    result={}
    with zipfile.ZipFile(path) as z:
        for i,sheet in enumerate(sheets,1):
            root=ET.fromstring(z.read(f'xl/worksheets/sheet{i}.xml'))
            values={}
            for c in root.findall('.//s:c',ns):
                v=c.find('s:v',ns)
                if c.attrib.get('t','n')=='n' and v is not None and c.find('s:f',ns) is None:
                    values[c.attrib['r']]=v.text
            result[sheet]=values
    return result


def diavik_measure(field, unit, value, coord, token=None):
    m=measure(field,unit,value,coord,field,token=token)
    if m['raw_token'].strip().lower()=='bdl':
        m['qualifier']='below_detection_limit'
        m['source_metadata']={'detection_limit_status':'not numerically reported'}
    if field=='FeO':
        # EPMA table reports FeO; neither oxidation state nor total-iron convention independently certified.
        # Do not assert FeOt or tag this as independently measured ferrous Fe.
        m['source_metadata']={'iron_form_note':'FeO as printed; total/ferrous distinction not independently verified'}
    if field=='Total':
        m['value_kind']='source_derived'
    return m


def campaign_index(path):
    w=openpyxl.load_workbook(path,data_only=False)
    s=w['Event table']
    if s.cell(1,1).value!='Label (Sample ID)':
        raise ValueError('unexpected campaign header')
    index={}
    for i in range(2,22):
        label=raw(s.cell(i,1).value)
        if not re.fullmatch(r'DDM_\d+',label):
            raise ValueError('unexpected campaign label')
        key=label.replace('_','-')
        if key in index:
            raise ValueError('duplicate campaign sample')
        index[key]=dict(campaign_label_raw=label,campaign_source_locator=f'Event table!A{i}:L{i}',
            campaign_rock_initial=raw(s.cell(i,11).value),
            campaign_pipe_raw=raw(s.cell(i,6).value),
            campaign_geology_comment=raw(s.cell(i,12).value))
    return index


def rows_for_sheet(s, tokens, campaign, filename, phase, original, is_trace, expected_samples):
    header_row=14 if is_trace else 12
    rock_row=18 if is_trace else 16
    class_row=rock_row+1
    phase_row=rock_row+2
    if s.cell(header_row,1).value!='Sample #' or s.cell(phase_row,1).value!='Mineral:':
        raise ValueError(f'Unexpected header {s.title}')
    if is_trace:
        analyte_rows=list(range(23,43))+list(range(44,65))
        headers=TRACE_HEADERS
        method='LA-ICP-MS'
        if 'sample averages' not in s.cell(3,1).value or 'ppm' not in s.cell(3,1).value:
            raise ValueError('unverified LA-ICP-MS units')
    else:
        start=23 if phase=='orthopyroxene' else 22
        analyte_rows=list(range(start,start+13))
        headers=MAJOR_HEADERS
        method='EPMA/WDS'
        if s.cell(start-1,1).value!='Oxides [wt.%]' or 'averages' not in s.cell(2,1).value:
            raise ValueError('unverified EPMA units')
    if tuple(s.cell(i,1).value for i in analyte_rows)!=headers:
        raise ValueError(f'Unexpected analyte order {s.title}')
    cols=[]
    mean_cols=[]
    for c in range(2,s.max_column+1):
        header=s.cell(header_row,c).value
        if isinstance(header,str) and re.fullmatch(r'DDM-\d+',header.strip()):
            cols.append(c)
        elif header=='Mean':
            mean_cols.append(c)
        elif header is not None:
            raise ValueError(f'unexpected sample/summary column header {header!r}')
    if len(cols)!=expected_samples or len(mean_cols)!=(2 if is_trace else 0):
        raise ValueError(f'Unexpected sample and mean counts: {s.title}')
    records=[]
    seen=set()
    for c in cols:
        col=get_column_letter(c)
        sample_raw=s.cell(header_row,c).value
        sample=sample_raw.strip()
        if sample in seen or sample not in campaign:
            raise ValueError(f'unknown or duplicate sample {sample!r}')
        seen.add(sample)
        if s.cell(phase_row,c).value!=original:
            raise ValueError(f'mineral label differs from reviewed sheet {s.title}:{col}')
        ms=[]
        for i,h in zip(analyte_rows,headers):
            cell=s.cell(i,c)
            if cell.data_type=='f':
                raise ValueError(f'formula in analytical cells {s.title}!{cell.coordinate}')
            m=diavik_measure(h,'ppm' if is_trace else 'wt.%',cell.value,
                f'{s.title}!{cell.coordinate}',tokens.get(cell.coordinate))
            if m['qualifier'] not in (None,'below_detection_limit'):
                raise ValueError(f'Unexpected measurement token: {s.title}!{cell.coordinate}')
            ms.append(m)
        campaign_meta=campaign[sample]
        rock=s.cell(rock_row,c).value
        if rock not in ('eclogite','pyroxenite'):
            raise ValueError(f'unknown reported rock classification {rock!r}')
        meta=dict(analysis_kind='sample_mineral_average', sample_label_raw=sample_raw,
            source_file=PANGAEA+filename, source_sha256=FILES[filename],
            source_sheet=s.title, study_doi=ARTICLE,
            classification_raw=raw(s.cell(class_row,c).value),
            latitude_raw=raw(s.cell(header_row+1,c).value),
            longitude_raw=raw(s.cell(header_row+2,c).value),
            host='kimberlite-hosted xenolith',
            **campaign_meta)
        if phase=='orthopyroxene':
            meta['mineral_comment_raw']=' '.join(raw(s.cell(i,c).value) for i in (19,20)).strip()
        rec=record(f'{s.title}-{sample}',f'{s.title}!{col}{header_row}:{col}{analyte_rows[-1]}',original,
            phase,sample,method,rock,REGION,CITATION,DOI,'aggregate',ms,meta)
        records.append(rec)
    return records


def stage_diavik(source_dir, out):
    # Three chemistry/campaign files required. Spectra are never made into concentration records.
    for name in list(FILES)[:3]:
        path=source_dir/name
        if sha(path.read_bytes())!=FILES[name]:
            raise ValueError(f'Source digest mismatch: {name}; re-review metadata and layout')
    spectra=source_dir/list(FILES)[3]
    if spectra.exists() and sha(spectra.read_bytes())!=FILES[spectra.name]:
        raise ValueError('FTIR source digest mismatch')
    campaign=campaign_index(source_dir/list(FILES)[0])
    result={}
    for label,filename,spec in [
        ('epma',list(FILES)[1], [('EPMA analyses - garnet','garnet','Grt',20),
        ('EPMA analyses - clinopyroxene','clinopyroxene','Cpx',20),
        ('EPMA analyses - orthopyroxe','orthopyroxene','Opx',5)]),
        ('la-icp-ms',list(FILES)[2],[('ICP analyses - garnet','garnet','Grt',20),
        ('ICP analyses - clinopyroxene','clinopyroxene','Cpx',20)])]:
        path=source_dir/filename
        book=openpyxl.load_workbook(path,data_only=False)
        if book.sheetnames!=[r[0] for r in spec]:
            raise ValueError('Unexpected Diavik sheet list')
        tokens=source_tokens(path,book.sheetnames)
        rr=[]
        for name,phase,original,count in spec:
            rr.extend(rows_for_sheet(book[name],tokens[name],campaign,filename,phase,original,label=='la-icp-ms',count))
        bdl=sum(m['qualifier']=='below_detection_limit' for r in rr for m in r['measurements'])
        if bdl!=(84 if label=='la-icp-ms' else 0):
            raise ValueError('Unexpected count of censored source tokens')
        slug='diavik-gose-2025-'+label
        result[slug]=pack(out,slug,'2025-02-12',f'Diavik – {label} mineral sample averages',PANGAEA+filename,
            CITATION,rr,FILES[filename],DOI,
            transformation='Published per-sample averages only; no group means, computed endmembers, cations, or FTIR spectra in comparison data.',
            campaign_source_url=PANGAEA+list(FILES)[0],campaign_source_sha256=FILES[list(FILES)[0]],
            study_doi=ARTICLE,below_detection_count=bdl,
            spectra_status='Excluded: absorbance, not H2O concentration.')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',required=True,type=Path)
    parser.add_argument('--output-dir',required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(stage_diavik(args.source_dir,args.output_dir),ensure_ascii=False,indent=2,sort_keys=True))


if __name__=='__main__':
    main()
