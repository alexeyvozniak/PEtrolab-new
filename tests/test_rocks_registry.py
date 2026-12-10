from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import json
import sqlite3
import unittest

from petrolab.ndjson_service import handle_request
from petrolab.import_apply import open_project, apply_import_plan, retract_latest_import
from petrolab.desktop_workflow import suggest_import_recipe
from petrolab.import_preview import inspect_source, create_import_plan, semantic_fingerprint
from petrolab.project_archive import export_project_archive, restore_project_archive


class RocksRegistryTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.path = self.root/'project.sqlite'
        self.s = str(uuid4())
        self.tw = str(uuid4())
        with closing(open_project(self.path)) as db, db:
            db.executemany('INSERT INTO sample VALUES (?,?,?)',[(self.s,'18КЛ-20','now'),(self.tw,'18KЛ-20','now')])
        self.base = dict(author='Петрограф',basis='Наблюдения в шлифе',scheme_version='2026')

    def request(self, command, **data):
        return handle_request(dict(protocol_version='1.0',request_id=str(uuid4()),
                                   command='project.rocks.'+command,payload={'project_database_path':str(self.path),**data}))

    def ok(self,command,**data):
        response=self.request(command,**data)
        self.assertIn('result',response)
        return response['result']

    def new_type(self,**kw):
        return self.ok('type.save',**{**self.base,'expected_revision':0,'name_ru':'Айликит',**kw})

    def assign(self, rock, **kw):
        return self.ok('assignment.save',**{**self.base,'expected_revision':0,'sample_id':self.s,'rock_type_id':rock,
                                           'status':'accepted','confidence':'working',**kw})

    def batch(self):
        src=self.root/'field.csv'
        src.write_text('Analysis,Rock,SiO2 (wt.%)\nA1,дайка?,0\nA2,Туф,<0.02\nA3,Туф,43\n',encoding='utf-8')
        recipe=suggest_import_recipe(src)['recipe']
        plan=create_import_plan(inspect_source(src),recipe)
        recipe['global_decisions']['sample_assignments']={r['preview_id']:{'sample_id':self.s,'sample_name':'18КЛ-20',
            'mode':'existing','decided_at':'2026-12-10T00:00:00Z'} for r in plan['planned_records'][:2]}
        recipe['semantic_fingerprint']=semantic_fingerprint(recipe)
        return apply_import_plan(self.path,src,recipe)

    def test_exact_links_raw_projection_and_domain_are_independent(self):
        batch=self.batch()
        before=(self.root/'field.csv').read_bytes()
        card=self.ok('sample',sample_id=self.s)
        self.assertEqual(len(card['analyses']),2)
        self.assertEqual([a['identity'] for a in card['analyses']],[['A1'],['A2']])
        self.assertEqual([r['domain'] for r in card['analyses']],['unknown','unknown'])
        self.assertEqual([(r['raw_token'],r['source_cell']) for r in card['raw_names']],[('дайка?','B2'),('Туф','B3')])
        self.assertEqual(self.ok('list',query='ТУФ')['samples'][0]['definition_state'],'conflicting_sources')
        orphan=self.ok('unlinked')['analyses']
        self.assertEqual(len(orphan),1)
        self.assertIsNone(orphan[0]['sample_id'])
        self.assertEqual(orphan[0]['raw_names'][0]['source_cell'],'B4')
        for row,dom in zip(card['analyses'],('whole-rock','mineral'),strict=True):
            self.ok('analysis_domain.save',analysis_id=row['analysis_id'],domain=dom,author='A',basis='Подтверждён материал',expected_revision=0)
        status=self.ok('list',query='18КЛ-20')['samples'][0]
        self.assertEqual((status['whole_rock_count'],status['mineral_count'],status['unknown_count']),(1,1,0))
        self.assertEqual(self.ok('sample',sample_id=self.tw)['analyses'],[])
        self.assertEqual(self.ok('sample',sample_id=self.s)['assignments'],[])
        self.assertEqual((self.root/'field.csv').read_bytes(),before)
        with closing(open_project(self.path)) as db:
            self.assertEqual([r[0] for r in db.execute('SELECT raw_token FROM measurement ORDER BY source_row_number')],['0','<0.02','43'])
        retract_latest_import(self.path,batch['import_batch_id'])
        self.assertEqual(self.ok('sample',sample_id=self.s)['analyses'],[])
        self.assertEqual(self.ok('sample',sample_id=self.s)['raw_names'],[])
        self.assertEqual(self.ok('unlinked')['analyses'],[])
        fail=self.request('analysis_domain.save',analysis_id=card['analyses'][0]['analysis_id'],domain='other',author='A',basis='reason',expected_revision=1)
        self.assertEqual(fail['error']['code'],'ANALYSIS_UNAVAILABLE')

    def test_project_locality_filter_is_stable_across_pagination(self):
        with closing(open_project(self.path)) as db, db:
            db.execute("INSERT INTO sample_context VALUES (?,?,?,?,?,?,?)", (self.s,"Участок А","","","","",1))
        rows=self.ok('list',locality='ЧАСТОК а',limit=1)
        self.assertEqual(rows['total'],1)
        self.assertEqual([(r['sample_id'],r['locality']) for r in rows['samples']],[(self.s,'Участок А')])
        self.assertEqual(self.ok('list',locality='Участок А',offset=1)['samples'],[])
        self.assertEqual(self.ok('list',locality='Нет такого участка')['total'],0)
        self.assertIn('error',self.request('list',locality=['not a string']))

    def test_scopes_concurrency_historical_labels_and_retraction(self):
        rid=self.new_type(synonyms=['Лампрофир'])['rock_type_id']
        self.assign(rid)
        self.assertEqual(self.ok('list',query='ЛАМПРОФИР')['samples'][0]['sample_id'],self.s)
        self.new_type(rock_type_id=rid,expected_revision=1,name_ru='Изменённый айликит')
        self.assign(None,expected_revision=1,status='hypothesis')
        self.assign(rid,purpose='protolith')
        card=self.ok('sample',sample_id=self.s)
        self.assertEqual({(r['purpose'],r['status'],r['name_ru']) for r in card['assignments']},{
            ('protolith','accepted','Изменённый айликит'),('observed','hypothesis',None),('observed','accepted','Айликит')})
        conflict=self.request('assignment.save',**self.base,sample_id=self.s,rock_type_id=rid,expected_revision=1,status='accepted',confidence='low')
        self.assertEqual(conflict['error']['code'],'ROCK_REVISION_CONFLICT')
        self.assign(None,expected_revision=2)
        self.assign(None,expected_revision=3,status='retracted',replaces_revision=3)
        card=self.ok('sample',sample_id=self.s)
        self.assertEqual([(r['purpose'],r['status']) for r in card['assignments']],[('observed','hypothesis'),('protolith','accepted')])
        self.assertEqual(self.ok('list',query='18КЛ-20')['samples'][0]['definition_state'],'hypothesis_only')
        other=self.ok('list',scheme_id='other',query='18КЛ-20')['samples'][0]
        self.assertEqual((other['definition_state'],other['scope_revision']),('no_source',0))
        self.assertEqual(self.ok('list',purpose='protolith',rock_type_id=rid)['total'],1)
        self.assertEqual(self.ok('list',rock_type_id=rid)['total'],0)

    def test_foreign_evidence_archived_types_cycles_and_history_are_guarded(self):
        first=self.new_type()['rock_type_id']
        second=self.new_type(name_ru='Дочерний',parent_id=first)['rock_type_id']
        data={**self.base,'rock_type_id':first,'expected_revision':1,'name_ru':'Порода','parent_id':second}
        self.assertEqual(self.request('type.save',**data)['error']['code'],'INVALID_REQUEST')
        with closing(open_project(self.path)) as db,db:
            db.execute("INSERT INTO sample_note VALUES (?,?,?,?,?)",('n1',self.tw,'A','note','now'))
        data={**self.base,'sample_id':self.s,'rock_type_id':first,'status':'accepted','confidence':'low','expected_revision':0,
              'evidence':[{'kind':'note','id':'n1'}]}
        self.assertEqual(self.request('assignment.save',**data)['error']['code'],'ROCK_EVIDENCE_UNAVAILABLE')
        self.assign(first)
        self.new_type(rock_type_id=first,expected_revision=1,archived=True)
        self.assertEqual(self.request('assignment.save',**{**data,'expected_revision':1,'evidence':[]})['error']['code'],'ROCK_TYPE_UNAVAILABLE')
        self.assertEqual(self.ok('sample',sample_id=self.s)['assignments'][0]['name_ru'],'Айликит')
        with closing(open_project(self.path)) as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute('UPDATE rock_assignment_revision SET basis=?',('overwrite',))
        with closing(open_project(self.path)) as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute("""INSERT INTO rock_assignment_revision SELECT sample_id,purpose,scheme_id,revision+1,scheme_version,
                       rock_type_id,type_revision,status,confidence,author,basis,evidence_json,NULL,created_at FROM rock_assignment_revision""")

    def test_archive_roundtrip_exact_ids_and_revisions(self):
        self.batch()
        rid=self.new_type()['rock_type_id']
        before=self.ok('sample',sample_id=self.s)
        self.assign(rid,evidence=[{'kind':'raw_name','id':before['raw_names'][0]['analysis_source_metadata_id']}])
        expected=self.ok('sample',sample_id=self.s)
        arc=self.root/'archive.petrolab'
        export_project_archive(self.path,str(arc),'full')
        restored=self.root/'restored'
        restore_project_archive(str(arc),str(restored))
        self.path=restored/'project.sqlite'
        self.assertEqual(self.ok('sample',sample_id=self.s),expected)
        with closing(open_project(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_explicit_domain_selection_and_raw_search_are_read_only(self):
        self.batch()
        current=self.ok('sample',sample_id=self.s)
        a,b=current['analyses']
        rock=self.new_type()['rock_type_id']
        self.assign(rock)
        self.ok('analysis_domain.save',analysis_id=a['analysis_id'],domain='whole-rock',author='A',basis='XRF of bulk powder',expected_revision=0)
        self.ok('analysis_domain.save',analysis_id=b['analysis_id'],domain='mineral',author='B',basis='Separate',expected_revision=0)
        snapshot=self.path.read_bytes()
        ore=self.ok('analyses',rock_type_id=rock,domain='whole-rock')
        self.assertEqual((ore['total'],ore['sample_count']),(1,1))
        self.assertEqual([(i['analysis_id'],i['domain_revision'],i['assignment_revision'],i['type_revision']) for i in ore['analyses']],[(a['analysis_id'],1,1,1)])
        self.assertEqual(self.request('analyses',rock_type_id=rock)['error']['code'],'INVALID_REQUEST')
        self.assertEqual(self.ok('analyses',rock_type_id=rock,domain='whole-rock',purpose='protolith')['total'],0)
        self.assertEqual(self.ok('sources',query='ТУФ',limit=1,offset=1)['raw_names'][0]['sample_id'],None)
        self.assertEqual(self.ok('sources',sample_id=self.s,query='ТУФ')['total'],1)
        self.assertEqual(self.path.read_bytes(),snapshot)

    def test_partial_v26_trigger_or_view_fails_closed_before_backup_or_rewrite(self):
        for sql in ('DROP TRIGGER rock_accept_guard;',
                    'DROP VIEW rock_raw_name; CREATE VIEW rock_raw_name AS SELECT 1 AS raw_token;',
                    'DROP TRIGGER analysis_domain_revision_no_delete;'):
            with self.subTest(sql=sql):
                path=self.root/(str(uuid4())+'.sqlite')
                with closing(open_project(path)) as db:
                    db.executescript(sql)
                before=path.read_bytes()
                from petrolab.import_preview import ImportCommandError
                with self.assertRaises(ImportCommandError) as fail:
                    open_project(path)
                self.assertEqual(fail.exception.code,'PROJECT_SCHEMA_UNSUPPORTED')
                self.assertEqual(fail.exception.details,{'incompatible_migration':26})
                self.assertEqual(path.read_bytes(),before)
                self.assertFalse(list(self.root.glob(path.name+'.before-*')))
