import sys,sqlite3,os
from pathlib import Path
from contextlib import closing
base=Path(os.environ["APPDATA"])/"org.petrolab.desktop"
db=base/"petrolab-v2.sqlite"
if sys.argv[1]=="seed":
    sys.path[:0]=["candidate-source/tests","candidate-source/src"]
    from test_september_pilot import create_september_project
    base.mkdir(exist_ok=True,parents=True)
    assert not db.exists()
    original,_=create_september_project(base)
    original.rename(db)
else:
    backup,=base.glob("petrolab-v2.sqlite.before-v11-*.bak")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("ATTACH ? AS old",(backup.as_uri()+"?mode=ro",))
        assert c.execute("SELECT max(version) FROM old.schema_migration").fetchone()==(15,)
        assert c.execute("SELECT max(version) FROM schema_migration").fetchone()==(28,)
        assert c.execute("PRAGMA integrity_check").fetchone()==("ok",)
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        for table in ["analysis","measurement","source_file","source_cell_provenance"]:
            for a,b in [("main","old"),("old","main")]:
                assert not c.execute(f"SELECT * FROM {a}.{table} EXCEPT SELECT * FROM {b}.{table}").fetchall()
        print("DEFAULT_PROJECT_VERIFIED 15 -> 28, backup and measurements identical")

