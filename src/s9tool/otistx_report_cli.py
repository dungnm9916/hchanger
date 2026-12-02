"""Generate an unredacted LOCAL comparison-policy report, never device acceptance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

from .otistx_protocol import decode
from .otistx_report_policy import evaluate
from .report_html import comparison_policy_html
from .report_share_cli import ExportFailure, _ancestors, _normal, _read, _write_exclusive


def _json(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8')


def generate_report(comparison, policy, output):
    """Exclusive three-file local output. Partial failures retain files and report uncertainty.

    Reuses share CLI's bounded normal-file/exclusive-write guards. These guards
    are not a hostile concurrent-directory sandbox or power-loss transaction.
    Input identities remain visible; use report_share_cli for a sanitized bundle.
    """
    created = False
    try:
        comparison, policy, output = (Path(os.path.abspath(p)) for p in (comparison, policy, output))
        raw_comparison, raw_policy = _read(comparison), _read(policy)
        data, rules = decode(raw_comparison.decode('utf-8')), decode(raw_policy.decode('utf-8'))
        result = evaluate(data, rules)
        result_bytes = _json(result)
        html_bytes = ('<!doctype html><html lang="vi"><head><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1">'
                      '<title>Báo cáo policy cục bộ</title></head><body>'
                      '<h1>LOCAL · UNREDACTED</h1><p>Báo cáo cục bộ có thể chứa danh tính trường và nguồn. '
                      'Chưa khử thông tin để chia sẻ. Dùng python -m s9tool.report_share_cli '
                      'để tạo gói dữ liệu dẫn xuất đã lọc. Báo cáo được tạo không cấp nghiệm thu thiết bị.</p>'
                      + comparison_policy_html(data, rules) + '</body></html>') .encode('utf-8')
        hashes = {'policy-result.json': hashlib.sha256(result_bytes).hexdigest(),
                  'report.html': hashlib.sha256(html_bytes).hexdigest()}
        manifest = _json(dict(schema=1, scope='LOCAL_UNREDACTED_POLICY_REPORT',
                              original_sha256=dict(comparison=hashlib.sha256(raw_comparison).hexdigest(),
                                                   policy=hashlib.sha256(raw_policy).hexdigest()),
                              derived_sha256=hashes, raw_attachments_included=False,
                              share_safe=False, device_acceptance_granted=False,
                              overall_device_result='NOT_EVALUATED'))
        _ancestors(output)
        if os.path.lexists(output):
            raise ExportFailure('OUTPUT_EXISTS')
        output.mkdir()
        created = True
        _normal(output, directory=True)
        for name, raw in [('policy-result.json', result_bytes), ('report.html', html_bytes), ('manifest.json', manifest)]:
            _write_exclusive(output / name, raw)
        return dict(output_directory=str(output), report_generated=True,
                    review_status=result['review_status'], device_acceptance_granted=False,
                    derived_sha256=hashes)
    except ExportFailure as error:
        raise ExportFailure(error.code, created) from None
    except (OSError, ValueError, TypeError):
        raise ExportFailure('REPORT_WRITE_FAILED' if created else 'INVALID_INPUT_OR_PATH', created) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description='Create an unredacted LOCAL policy report in a NEW directory.')
    for flag in ('comparison', 'policy', 'output'):
        parser.add_argument('--' + flag, required=True)
    args = parser.parse_args(argv)
    try:
        result = generate_report(args.comparison, args.policy, args.output)
    except ExportFailure as error:
        print(json.dumps(dict(error=error.code, partial_output=error.partial_output)), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
