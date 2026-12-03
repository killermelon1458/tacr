#!/usr/bin/env python3
"""Verify specification package coverage and export a deterministic local ZIP."""
import argparse
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SUMS = ROOT / 'PACKAGE_SHA256SUMS.txt'


def package_paths():
    return sorted([
        *ROOT.glob('*.md'),
        *(ROOT / 'test-vectors').glob('*.json'),
        *(ROOT / 'test-vectors').glob('*.md'),
        *(ROOT / 'tools').glob('*.py'),
        *(ROOT / 'tools').glob('*.java'),
    ])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--write-checksums', action='store_true')
    parser.add_argument('--export', type=Path)
    args = parser.parse_args()
    paths = package_paths()
    checksums = ''.join(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  '
                        f'{path.relative_to(ROOT).as_posix()}\n' for path in paths)
    if args.write_checksums:
        SUMS.write_text(checksums)
    if SUMS.read_text() != checksums:
        raise SystemExit('Package checksum or coverage mismatch')
    print(f'Package SHA-256 coverage: {len(paths)} files')
    if args.export:
        with zipfile.ZipFile(args.export, 'x') as archive:
            for path in sorted([*paths, SUMS]):
                name = 'tacr-v1-draft2/' + path.relative_to(ROOT).as_posix()
                entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, path.read_bytes(), zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(args.export) as archive:
            if archive.testzip() is not None:
                raise SystemExit('Export ZIP integrity check failed')
        print(f'Exported {args.export}')


if __name__ == '__main__':
    main()
