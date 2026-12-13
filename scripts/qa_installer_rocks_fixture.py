"""Write a new synthetic file only; never take a caller-supplied project as input."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from test_rock_harker import HarkerTests


def seed(directory):
    directory.mkdir()  # Must not reuse any existing workspace.
    destination = directory / "synthetic-rocks.sqlite"
    fixture = HarkerTests()
    try:
        fixture.setUp()
        with closing(sqlite3.connect(fixture.db)) as source, closing(sqlite3.connect(destination)) as target:
            source.backup(target)
        return dict(projectPath=str(destination), samples=[fixture.s, fixture.t], analyses=fixture.ids)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    print(json.dumps(seed(Path(sys.argv[1]).resolve())))
