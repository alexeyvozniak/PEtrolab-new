"""Independent chemical-family and label acceptance regressions; wholly synthetic rows."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
from petrolab.mineral_recognition_extended import recognize_mineral_extended
from petrolab.mineral_verification import verify_record


def measured_record(label, **oxides):
    values = dict(SiO2=0, Al2O3=0, MgO=0, CaO=0, Na2O=0, K2O=0, FeOt=0)
    values.update(oxides)
    return dict(preview_id='symbolic-test', reported_mineral={'value': label, 'raw_token': label},
                measurements=[dict(field=field, unit='wt.%', raw_token=str(value), value_status='numeric')
                              for field, value in values.items()])


class MineralRecognitionSafetyTests(unittest.TestCase):
    def test_calcium_iron_garnet_does_not_become_monticellite(self):
        # Synthetic Ca-Fe-Ti silicate has Ca/Si ~1, (Mg+Fe+Mn)/Si ~0.6,
        # like calcic ferric garnet rather than Ca(Mg,Fe)SiO4. No Fe valence is assigned.
        values = dict(SiO2=34.5, CaO=32.4, FeOt=24.2, TiO2=3.5, Al2O3=2, MgO=0.2, MnO=0.5,
                      Na2O=0.1, K2O=0.0, ZrO2=1.2)
        result = recognize_mineral_extended(values)
        self.assertEqual(result.target, 'garnet')
        self.assertEqual(result.confidence, 'medium')
        self.assertNotIn('monticellite', {item.target for item in result.candidates})

    def test_ideal_monticellite_and_ferrous_analogue_remain_candidates(self):
        # Independently calculated from ideal CaMgSiO4 and CaFeSiO4 oxide stoichiometry.
        for vals in (dict(SiO2=38.4, CaO=35.8, MgO=25.8), dict(SiO2=32.0, CaO=29.8, FeO=38.2)):
            with self.subTest(vals=vals):
                result = recognize_mineral_extended(vals)
                self.assertEqual(result.target, 'monticellite')
                self.assertNotIn('garnet', {item.target for item in result.candidates})

    def test_ideal_melilite_endmembers_are_not_monticellite(self):
        for vals in (dict(SiO2=44.1, CaO=41.1, MgO=14.8), dict(SiO2=21.9, CaO=40.9, Al2O3=37.2)):
            with self.subTest(vals=vals):
                result = recognize_mineral_extended(vals)
                self.assertEqual(result.target, 'melilite-group')
                self.assertNotIn('monticellite', {item.target for item in result.candidates})

    def test_reported_exact_bilingual_and_context_labels_are_not_rewritten(self):
        apatite=dict(P2O5=42, CaO=55, F=3)
        mica=dict(SiO2=40, Al2O3=13, MgO=29, K2O=11, FeOt=2)
        albite=dict(SiO2=69, Al2O3=19, Na2O=12)
        for label, oxides, expected in [('Ap', apatite, 'apatite'), ('Апатит', apatite, 'apatite'),
                  ('Мегакристалл неизвестной слюды', mica, None), ('Флогопит', mica, 'trioctahedral mica'),
                  ('Megacryst phlogopite', mica, 'trioctahedral mica'), ('Late Albite', albite, 'plagioclase')]:
            with self.subTest(label=label):
                record=measured_record(label, **oxides); before=deepcopy(record)
                result=verify_record(record)
                self.assertEqual(result['reported_mineral'], label)
                self.assertEqual(result['reported_chemical_target'], expected)
                self.assertEqual(result['status'], 'consistent' if expected else 'unrecognized_reported')
                self.assertIsNone(result['accepted'])
                self.assertEqual(record, before)
        broad=verify_record(measured_record('Late mica', **mica))
        self.assertEqual(broad['reported_mineral'], 'Late mica')
        self.assertIsNone(broad['reported_chemical_target'])
        self.assertEqual(broad['reported_mineral_family'], 'mica')
        self.assertEqual(broad['status'], 'consistent')
        self.assertIsNone(broad['accepted'])
        conflict=verify_record(measured_record('Гранат', **apatite))
        self.assertEqual(conflict['status'], 'conflict')
        self.assertIsNone(conflict['accepted'])

    def test_cross_basis_total_iron_blocks_suggestion(self):
        record=measured_record('Оливин', SiO2=40, MgO=40, FeOt=10, Fe2O3=10)
        result=verify_record(record)
        self.assertEqual(result['status'], 'insufficient_input')
        self.assertIn('overlapping_iron_basis', result['issues'])
        self.assertIsNone(result['prediction'])

    def test_ndjson_import_acceptance_preserves_labels_and_qualified_domain(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'synthetic.csv'; db=Path(temp)/'synthetic.sqlite'
            labels=['Флогопит', 'Late mica', 'Гранат', 'неизвестная слюда', 'Флогопит']
            source.write_text('Analysis,Название минерала,SiO2 (wt.%),Al2O3 (wt.%),MgO (wt.%),CaO (wt.%),Na2O (wt.%),K2O (wt.%),FeOt (wt.%)\n'+
                              '\n'.join(f'QA{i},{label},40,13,29,0,0,11,2' for i,label in enumerate(labels))+'\n', encoding='utf-8')
            original=source.read_bytes()
            def start():
                return subprocess.Popen([sys.executable, str(root/'scripts/petrolab_service.py')], cwd=root,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        encoding='utf-8')
            process=start()
            def request(op, **payload):
                process.stdin.write(json.dumps({'protocol_version':'1.0', 'request_id':str(uuid4()), 'command':op,
                    'payload':{'project_database_path':str(db), **payload}}, ensure_ascii=False)+'\n');process.stdin.flush()
                return json.loads(process.stdout.readline())
            def ok(op, **payload):
                response=request(op,**payload)
                self.assertIn('result', response, response)
                return response['result']
            def stop():
                process.stdin.close(); process.wait(timeout=10); process.stdout.close(); process.stderr.close()
            try:
                current=ok('import.workspace.create', sources=[{'staged_path':str(source)}])
                def decide(**decision):
                    nonlocal current
                    state=current['session']
                    current=ok('import.workspace.apply_decision', workspace_id=state['workspace_id'],
                               source_id=state['active_source_id'], expected_revision=state['draft_revision'], decision=decision)
                rows=current['active']['plan']['planned_records']
                self.assertEqual([r['reported_mineral']['raw_token'] for r in rows], labels)
                block=current['active']['plan']['block_summaries'][0]
                for domain, indexes in [('mineral',[0,1]), ('whole-rock',[4])]:
                    decide(kind='analysis_domain', block_id=block['block_id'], scope_fingerprint=block['domain_scope_fingerprint'],
                           preview_ids=[rows[i]['preview_id'] for i in indexes], domain=domain, author='QA', basis='synthetic explicit domain')
                decide(kind='verify_minerals')
                verified=current['active']['plan']['planned_records']
                outcomes=[r['mineral_verification'] for r in verified]
                self.assertEqual([r['status'] for r in outcomes], ['consistent','consistent','conflict','unrecognized_reported','insufficient_input'])
                self.assertIsNone(outcomes[4]['prediction']);self.assertIn('non_mineral_domain', outcomes[4]['issues'])
                scopes=current['active']['mineral_acceptance_scopes'];self.assertEqual(len(scopes),1);self.assertEqual(scopes[0]['count'],2)
                decide(kind='accept_mineral', scope_id=scopes[0]['scope_id'])
                state=current['session']
                denied=request('import.workspace.apply_decision', workspace_id=state['workspace_id'],source_id=state['active_source_id'],
                    expected_revision=state['draft_revision'], decision={'kind':'accept_mineral','preview_id':verified[4]['preview_id']})
                self.assertEqual(denied['error']['code'],'MINERAL_UNRESOLVED')
                ok('import.workspace.commit',workspace_id=state['workspace_id'],expected_revision=state['draft_revision'])
                before=ok('project.mineral_identification.list')['identifications']
                self.assertEqual([r['reported_mineral'] for r in before],labels)
                self.assertEqual([r['status'] for r in before], ['verified','verified','conflict','unrecognized_reported','insufficient_input'])
                stop();process=start()
                self.assertEqual(ok('project.mineral_identification.list')['identifications'],before)
                with closing(sqlite3.connect(db)) as con, con:
                    stored=con.execute('SELECT reported_mineral_json FROM analysis_import_semantics ORDER BY rowid').fetchall()
                    self.assertEqual([json.loads(r[0])['raw_token'] for r in stored], labels)
                    raw=con.execute('SELECT raw_token, canonical_field, source_cell FROM measurement ORDER BY rowid').fetchall()
                    self.assertEqual(len(raw),35)
                    self.assertEqual(raw[:7],[('40','SiO2','C2'),('13','Al2O3','D2'),('29','MgO','E2'),('0','CaO','F2'),
                                             ('0','Na2O','G2'),('11','K2O','H2'),('2','FeOt','I2')])
                ok('project.rocks.analysis_domain.save',analysis_id=before[0]['analysis_id'],domain='whole-rock',
                    expected_revision=1,author='QA',basis='synthetic domain correction')
                revised=ok('project.mineral_identification.list')['identifications'][0]
                self.assertEqual(revised['status'],'stale');self.assertIsNone(revised['prediction'])
                self.assertEqual(revised['previous_acceptance'], before[0]['accepted']);self.assertIsNone(revised['accepted'])
                with closing(sqlite3.connect(db)) as con, con:
                    self.assertEqual(con.execute('SELECT raw_token, canonical_field, source_cell FROM measurement ORDER BY rowid').fetchall(),raw)
                self.assertEqual(source.read_bytes(),original)
            finally:
                if process.poll() is None:stop()


if __name__ == '__main__':
    unittest.main()
