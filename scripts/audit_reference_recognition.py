#!/usr/bin/env python3
"""Read-only recognition coverage report for explicitly supplied public staged packs."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from petrolab.reference_recognition_audit import audit_reference_recognition


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='public reference bundle ZIP, bundle directory, datasets folder, or one staged pack')
    parser.add_argument('--output', type=Path, help='new report JSON outside input directory; default stdout')
    parser.add_argument('--max-records', type=int, default=100000, help='fail closed above this number; no partial report')
    parser.add_argument('--examples-per-group', type=int, default=2, help='bounded public-source disagreement examples (0–10)')
    args = parser.parse_args(argv)
    try:
        input_path = args.input.resolve(strict=True)
        output = None if args.output is None else args.output.expanduser().absolute()
        if output is not None:
            if output.exists() or output.is_symlink():
                raise ValueError('report destination must not already exist')
            resolved_output = output.resolve()
            if input_path.is_dir() and resolved_output.is_relative_to(input_path):
                raise ValueError('report destination must be outside source directory')
        report = audit_reference_recognition(args.input, max_records=args.max_records,
                                             examples_per_group=args.examples_per_group)
        text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
        if output is None:
            sys.stdout.write(text)
        else:
            with output.open('x', encoding='utf-8') as stream:
                stream.write(text)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(2, f'audit rejected: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
