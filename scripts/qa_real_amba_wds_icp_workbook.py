"""Public Amba workbook acceptance; requires the exact source file externally."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

import openpyxl
from petrolab.analyte_dictionary import ELEMENTS, recognize_analyte

repo, source = map(lambda x: Path(x).resolve(), sys.argv[1:3])
sha='16fd7cc2e486e694e4b5223450d910850f03c77788b25d5face703b1592e5335'
assert hashlib.sha256(source.read_bytes()).hexdigest()==sha
book=openpyxl.load_workbook(source,data_only=True);sheet=book['Table 3']
env=os.environ.copy();env['PYTHONPATH']=str(repo/'src')+os.pathsep+env.get('PYTHONPATH','')
with tempfile.TemporaryDirectory() as temp:
    db=Path(temp)/'project.sqlite'
    def start():return subprocess.Popen([sys.executable,str(repo/'scripts/petrolab_service.py')],
        cwd=repo,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
    proc=start()
    def close():proc.stdin.close();proc.wait(timeout=10);proc.stdout.close();proc.stderr.close()
    def call(op,**payload):
        req={'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
            'payload':{'project_database_path':str(db),**payload}}
        proc.stdin.write(json.dumps(req)+'\n');proc.stdin.flush()
        result=json.loads(proc.stdout.readline());assert 'result' in result,result
        return result['result']
    try:
        cur=call('import.workspace.create',sources=[{'staged_path':str(source)}]);r=cur['active']['recipe'];plan=cur['active']['plan']
        s3=next(x for x in r['sections'] if x['sheet_name']=='Table 3')
        s4=next(x for x in r['sections'] if x['sheet_name']=='Table 4')
        wds=[x for x in r['sections'] if x['sheet_name']=='Table 5']
        bounds=[(s['header_row'],s['data_start_row'],s['data_end_row'],s['data_start_column'],s['data_end_column']) for s in wds]
        assert bounds==[(4,5,15,2,11),(20,21,23,2,11),(28,29,31,2,11),(36,37,39,2,10)]
        wds_rows=[row for row in plan['planned_records'] if row['block_id'] in {s['block_id'] for s in wds}]
        assert len(wds_rows)==39 and not any(row['measurements'] for row in wds_rows)
        assert not any(i['code']=='TRANSPOSED_FIELDS_DIFFER' for i in plan['issues'])
        assert any(i['code']=='ANALYSIS_IDENTITY_REQUIRED' and i['block_id']==s4['block_id'] and i['source_column_index']==7 for i in plan['issues'])
        assert (s3['header_row'],s3['data_start_row'],s3['data_end_row'],s3['data_start_column'],s3['data_end_column'])==(2,8,53,4,12)
        auto3=[row for row in plan['planned_records'] if row['block_id']==s3['block_id']]
        assert len(auto3)==8 and not any(r['measurements'] for r in auto3)
        auto_summary=plan['summary']
        def decide(**decision):
            global cur
            s=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=s['workspace_id'],
                source_id=s['active_source_id'],expected_revision=s['draft_revision'],decision=decision)
        decide(kind='sections',decisions=[{'block_id':s['block_id'],'enabled':False} for s in r['sections'] if s['block_id']!=s3['block_id']])
        decisions=[]
        for m in s3['mappings']:
            field=recognize_analyte(m.get('source_header') or '')['canonical_field']
            d=dict(block_id=s3['block_id'],source_axis='row',source_index=m['source_row_index'])
            if field in ELEMENTS:d.update(target='Measurement',canonical_field=field,unit='ppm',method='ICP-MS')
            else:d.update(target='Ignore')
            decisions.append(d)
        decide(kind='mappings',decisions=decisions)
        plan=cur['active']['plan']
        assert plan['summary']['planned_analysis_count']==8 and plan['summary']['planned_measurement_count']==248
        assert cur['session']['readiness']['ready_to_commit']
        s=cur['session'];commit=call('import.workspace.commit',workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])
        assert (commit['analysis_count'],commit['measurement_count'])==(8,248)
        rows=call('project.analyses.list')['analyses'];assert len(rows)==8
        by={r['source_column_number']:r for r in rows}
        measured=0
        for c in [4,*range(6,13)]:
            row=by[c]
            assert row['identity']['Analysis']==sheet.cell(2,c).value
            assert row['sample_association']['sample_id'] is None
            for physical in range(8,54):
                field=recognize_analyte(str(sheet.cell(physical,1).value or ''))['canonical_field']
                if field not in ELEMENTS:continue
                source_cell=sheet.cell(physical,c);actual=source_cell.value;m=row['measurements'][field]
                assert m['source_cell']==source_cell.coordinate and m['unit']=='ppm'
                if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual
                elif actual is None:assert m['raw_token'] is None
                else:assert m['raw_token']==actual and m['numeric_value'] is None
                measured+=1
        close();proc=start();assert call('project.analyses.list')['analyses']==rows
        assert sha==hashlib.sha256(source.read_bytes()).hexdigest()
        print(json.dumps(dict(source_sha256=sha, auto_summary=auto_summary, auto_icp3='header 2, rows 8:53, columns D:L',
            table3_reviewed_elemental_fields=31, committed_analyses=8, exact_source_cells=measured,
            sample_links=0, wds_blocks=bounds, wds_preview_analyses=39, wds_auto_measurements=0,
            table4_misaligned_header_unresolved=True, source_unchanged=True, restart_identical=True,
            windows_native_tested=False),indent=2))
    finally:
        if proc.poll() is None:close()
