"""Exclusive local export for derived share bundles; no raw attachments."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

from .otistx_protocol import MAX_BYTES
from .report_share import build_share


class ExportFailure(ValueError):
    def __init__(self, code, partial_output=False):
        self.code = code
        self.partial_output = partial_output
        super().__init__(code)


def _normal(path, directory=None):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ExportFailure('AMBIGUOUS_PATH')
    if directory is True and not stat.S_ISDIR(info.st_mode):
        raise ExportFailure('INVALID_DIRECTORY')
    if directory is False and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ExportFailure('AMBIGUOUS_INPUT')
    return info


def _ancestors(path):
    for parent in reversed(path.parents):
        _normal(parent, directory=True)


def _read(path):
    _ancestors(path)
    before = _normal(path, directory=False)
    if before.st_size > MAX_BYTES:
        raise ExportFailure('INPUT_TOO_LARGE')
    with path.open('rb') as stream:
        actual = os.fstat(stream.fileno())
        if (actual.st_dev, actual.st_ino) != (before.st_dev, before.st_ino) or actual.st_nlink != 1 or not stat.S_ISREG(actual.st_mode):
            raise ExportFailure('INPUT_CHANGED')
        raw = stream.read(MAX_BYTES + 1)
        after = os.fstat(stream.fileno())
    if len(raw) > MAX_BYTES:
        raise ExportFailure('INPUT_TOO_LARGE')
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ExportFailure('INPUT_CHANGED')
    return raw


def _write_exclusive(path, raw):
    with path.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def export_share(comparison, policy, output):
    """Return safe success receipt; failures retain partial files without cleanup.

    Requires normal existing ancestors; rejects symlinks/reparse paths and
    multiply-linked inputs. Not a hostile concurrent-directory security sandbox
    or a power-loss atomic transaction across two files.
    """
    created = False
    try:
        comparison, policy, output = (Path(os.path.abspath(p)) for p in (comparison, policy, output))
        raw_comparison, raw_policy = _read(comparison), _read(policy)
        bundle = build_share(raw_comparison, raw_policy)
        _ancestors(output)
        if os.path.lexists(output):
            raise ExportFailure('OUTPUT_EXISTS')
        output.mkdir()  # exclusive; no parents or overwrite
        created = True
        _normal(output, directory=True)
        _write_exclusive(output / 'report.json', bundle.report_bytes)
        _write_exclusive(output / 'manifest.json', bundle.manifest_bytes)
        return dict(report_path=str(output / 'report.json'), manifest_path=str(output / 'manifest.json'),
                    derived_report_sha256=hashlib.sha256(bundle.report_bytes).hexdigest())
    except ExportFailure as error:
        raise ExportFailure(error.code, created) from None
    except (OSError, ValueError, TypeError):
        raise ExportFailure('EXPORT_FAILED' if created else 'INVALID_INPUT_OR_PATH', created) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description='Export a derived share report into a new directory.')
    parser.add_argument('--comparison', required=True)
    parser.add_argument('--policy', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    try:
        result = export_share(args.comparison, args.policy, args.output)
    except ExportFailure as error:
        print(json.dumps(dict(error=error.code, partial_output=error.partial_output)), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
