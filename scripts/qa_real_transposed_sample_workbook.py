"""Public Tazheran S9 acceptance replay; requires exact original workbook externally."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4
import xlrd

repo, source = map(lambda x: Path(x).resolve(), sys.argv[1:3])
env = os.environ.copy()
env["PYTHONPATH"] = str(repo / "src") + os.pathsep + env.get("PYTHONPATH", "")
sha = '0854193b61e4e2705907f946bbb76e60f24fadb903f2ba744d1b6fadb3b1b9a6'
assert hashlib.sha256(source.read_bytes()).hexdigest() == sha
sheet=xlrd.open_workbook(source).sheet_by_name('S9 Mll')
with tempfile.TemporaryDirectory() as temp:
    db=Path(temp)/'project.sqlite'
    def start():
        return subprocess.Popen([sys.executable,str(repo/'scripts/petrolab_service.py')],
            cwd=repo,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf-8')
    proc=start()
    def close():
        proc.stdin.close();proc.wait(timeout=10);proc.stdout.close();proc.stderr.close()
    def call(op,**payload):
        req={'protocol_version':'1.0','request_id':str(uuid4()),'command':op,
             'payload':{'project_database_path':str(db),**payload}}
        proc.stdin.write(json.dumps(req)+'\n');proc.stdin.flush()
        r=json.loads(proc.stdout.readline())
        assert 'result' in r,r
        return r['result']
    try:
        cur=call('import.workspace.create',sources=[{'staged_path':str(source)}])
        s9=next(s for s in cur['active']['recipe']['sections'] if s['sheet_name']=='S9 Mll')
        assert (s9['data_start_column'],s9['data_end_column'],s9['analysis_identity_policy'],s9['analysis_axis_field'])==(3,16,'source_column','Sample')
        auto_summary=cur['active']['plan']['summary']
        def decide(**decision):
            global cur
            s=cur['session'];cur=call('import.workspace.apply_decision',workspace_id=s['workspace_id'],
                source_id=s['active_source_id'],expected_revision=s['draft_revision'],decision=decision)
        changes=[{'block_id':s['block_id'],'enabled':False} for s in cur['active']['recipe']['sections'] if s['block_id']!=s9['block_id']]
        changes.append(dict(block_id=s9['block_id'],data_start_row=7,data_end_row=13,data_start_column=3,data_end_column=16,rebuild_mappings=True))
        decide(kind='sections',decisions=changes)
        sec=next(s for s in cur['active']['recipe']['sections'] if s['sheet_name']=='S9 Mll')
        decide(kind='mappings',decisions=[dict(block_id=sec['block_id'],source_axis='row',source_index=m['source_row_index'],
            target='Measurement',canonical_field=m['source_header'],unit='wt.%',method='SEM-EDS') for m in sec['mappings']])
        plan=cur['active']['plan']
        assert plan['summary']['planned_analysis_count']==14 and plan['summary']['planned_measurement_count']==98
        assert cur['session']['readiness']['ready_to_commit']
        assert sum(r['sample_association']['reported'] is not None for r in plan['planned_records'])==4
        assert sum(r['sample_association']['sample_id'] is not None for r in plan['planned_records'])==0
        readiness=cur['session']['readiness']
        s=cur['session'];commit=call('import.workspace.commit',workspace_id=s['workspace_id'],expected_revision=s['draft_revision'])
        assert (commit['analysis_count'],commit['measurement_count'])==(14,98)
        rows=call('project.analyses.list')['analyses'];assert len(rows)==14
        by={r['source_column_number']:r for r in rows}
        bdl=0
        for c in range(3,17):
            r=by[c]
            assert 'Source column' in r['identity']
            assert (r['identity']['Sample'] or '')==(sheet.cell_value(5,c-1) or '')
            assert r['sample_association']['sample_id'] is None
            for physical in range(7,14):
                field=sheet.cell_value(physical-1,1);actual=sheet.cell_value(physical-1,c-1);m=r['measurements'][field]
                assert m['source_cell']==f'{chr(64+c)}{physical}' and m['unit']=='wt.%'
                if isinstance(actual,(int,float)):assert float(m['raw_token'])==actual
                else:
                    assert m['raw_token']==actual and m['numeric_value'] is None
                    if m['value_status']=='below_detection_limit':bdl+=1
        close();proc=start();assert call('project.analyses.list')['analyses']==rows
        assert sha==hashlib.sha256(source.read_bytes()).hexdigest()
        print(json.dumps(dict(source_sha256=sha, auto_summary=auto_summary,
            auto_s9_data_columns='C:P', explicit_measurement_scope='B7:B13, C:P, wt.%, SEM-EDS',
            commit_analyses=14, exact_source_cells=98, bdl_cells=bdl, literal_sample_labels=4,
            blank_sample_headers_preserved=10, sample_links=0, ready=readiness['ready_to_commit'],
            restart_identical=True, source_unchanged=True, native_windows_tested=False),indent=2))
    finally:
        if proc.poll() is None:close()
