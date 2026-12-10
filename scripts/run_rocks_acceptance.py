"""Run independent acceptance gates; a skipped integrated scenario is not a pass."""
import argparse
from pathlib import Path
import sys
import unittest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--legacy-only', action='store_true',
                        help='Exercise only pre-core v25 fixtures, archive round-trip and failed-upgrade safety.')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / 'tests'), str(root / 'src')]
    from test_rocks_acceptance import RocksAcceptanceTests
    loader = unittest.TestLoader()
    tests = loader.getTestCaseNames(RocksAcceptanceTests)
    if args.legacy_only:
        tests = [t for t in tests if t in (
            'test_scientific_evidence_and_unlinked_same_label', 'test_failed_upgrade_is_atomic_and_its_backup_is_usable',
            'test_archive_roundtrip_of_legacy_inputs')]
    outcome = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(RocksAcceptanceTests(t) for t in tests))
    if outcome.skipped:
        print('Incomplete: integration gates were skipped. Use --legacy-only only for baseline checks.', file=sys.stderr)
    return 0 if outcome.wasSuccessful() and not outcome.skipped else 1


if __name__ == '__main__':
    sys.exit(main())
