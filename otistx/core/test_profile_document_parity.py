"""Shared seeded fixtures against actual frozen Python assess + Java Map assess.
Test-only Manager JSON AST bridge; never a platform codec, Android test or sync.
"""
from pathlib import Path
import base64
import copy
import datetime
import hashlib
import json
import os
import random
import struct
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
CORE = Path(__file__).resolve().parent
SEED = 0x4F544953444F4331
SECTIONS = 'identity build os hardware cpu gpu memory storage display identifiers telephony wifi wifi_runtime bluetooth network locale timezone system_metadata battery'.split()
out = ROOT / 'build/otistx-preflight/core-document-parity-v0.1' / (datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8])
out.mkdir(parents=True)
jdk = Path(os.environ.get('JAVA_HOME', str(ROOT.parents[1] / '.pchanger-java11/PFiles/BellSoft/LibericaJDK-11-Full')))
snapshot = out / 'source-snapshot'
java_sources = sorted((CORE / 'src').rglob('*.java')) + sorted((CORE / 'parity-tests').rglob('*.java')) + [ROOT / 'otistx/manager/src/vn/local/otistx/manager/StrictDraftJson.java', ROOT / 'otistx/codec/java/vn/local/otistx/json/StrictJson.java']
python_sources = [ROOT / 'src/s9tool' / name for name in ('__init__.py', 'otistx_profile_document.py', 'otistx_profile_json.py', 'otistx_protocol.py')]
for source in java_sources + python_sources + [Path(__file__).resolve()]:
    target = snapshot / source.relative_to(ROOT)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
sys.path.insert(0, str(snapshot / 'src'))
from s9tool.otistx_profile_document import assess  # actual production copy, immutable receipt


def fixture():
    return {'schema_version': 1, 'profile_id': 'parity', 'profile_version': 1, 'name': 'Fixture only',
            'created_at': '2026-10-26T00:00:00+07:00', 'updated_at': '2026-10-26T00:00:00+07:00',
            'template_id': None, 'sections': {key: {} for key in SECTIONS}, 'reference_evidence': []}


fixtures = []
def add(name, value, category='AGREED_SUBSET', raw=None, whitespace=False, exact_decimal=False):
    if raw is None:
        raw = json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    fixtures.append({'name': name, 'category': category, 'raw': raw, 'whitespace_map_replay': whitespace, 'exact_decimal_map': exact_decimal})


def changed(name, field, value, category='AGREED_SUBSET'):
    doc = fixture(); doc[field] = value; add(name, doc, category)


add('empty17', fixture())
for key in fixture():
    doc = fixture(); del doc[key]; add('missing-' + key, doc)
for key in SECTIONS:
    doc = fixture(); del doc['sections'][key]; add('missing-section-' + key, doc)
for key in ['active', 'verified', 'generation', 'activation_id', 'unexpected', 'draft_format']:
    changed('extra-' + key, key, True)
for value in [True, '1', 1.0, 0, 2]: changed('schema-' + repr(value), 'schema_version', value)
for value in [True, '1', 1.0, 0, -1, 2**63-1, 2**63]: changed('version-' + repr(value), 'profile_version', value)
for value in ['NONE', '', '../bad', 'x'*128, 'x'*129]: changed('ID-' + str(len(value)) + value[:8], 'profile_id', value)
for index, value in enumerate(['🚀'*128, '🚀'*129, '\u00a0\u0085', ' \t', '中文', '\u200b']): changed('name-' + str(index), 'name', value)
for stamp in ['2026-10-26T00:00:00Z', '2026-10-26T00:00:00+18:00', '2026-10-26T00:00:00-18:00',
              '2026-10-26T00:00:00+18:01', '2026-10-26T00:00:00+00:60', '2026-10-26T00:00:00+19:00',
              '2026-10-26T00:00:00.1Z', '2026-10-26T00:00:00.123456Z', '2026-10-26T00:00:00.1234567Z',
              '2026-10-26 00:00:00Z', '20261026T000000Z', '2026-W44-1T00:00:00Z',
              '2026-10-26T24:00:00Z', '2026-10-26T00:00:60Z', '2026-10-26T00:00:00+07:00:01',
              '0000-01-01T00:00:00Z', '0001-01-01T00:00:00Z']:
    doc = fixture(); doc['created_at'] = doc['updated_at'] = stamp; add('date-' + stamp, doc)
changed('date-before-fraction', 'updated_at', '2026-10-25T16:59:59.999999Z')
changed('date-equal-other-offset', 'updated_at', '2026-10-25T17:00:00Z')
for value in [None, [], {'unknown': {}}, {**fixture()['sections'], 'cpu': None}]: changed('sections-' + str(len(fixtures)), 'sections', value)
for count in [256, 257]: changed('evidence-' + str(count), 'reference_evidence', [{} for _ in range(count)])
changed('evidence-bad-item', 'reference_evidence', [True])
for levels in [61, 62]:
    doc = fixture(); nested = 'leaf'
    for _ in range(levels): nested = {'x': nested}
    doc['sections']['identity']['deep'] = nested; add('depth-' + str(levels), doc)
for token in ['1', '1.0', '1e0', '1e309', '1e-1001']:
    raw = json.dumps(fixture(), separators=(',', ':')).replace('"profile_version":1', '"profile_version":' + token)
    add('version-token-' + token, None, raw=raw)
for name, raw in [('duplicate', '{"profile_id":"a",' + json.dumps(fixture(), separators=(',', ':'))[1:]),
                  ('nan', json.dumps(fixture(), separators=(',', ':')).replace('"schema_version":1', '"schema_version":NaN')),
                  ('unpaired', json.dumps(fixture(), separators=(',', ':')).replace('"Fixture only"', '"\\ud800"'))]:
    add(name, None, raw=raw)
for key, value in [('long-string', 'a'*65537), ('integer-precision', 10**1000), ('node-count', [0]*65536)]:
    doc = fixture(); doc['sections']['identity']['value'] = value; add(key, doc, 'KNOWN_CORE_GUARD_GAP')
doc = fixture(); doc['sections']['identity']['value'] = 1e300; add('finite-large-float', doc, 'NUMERIC_REPRESENTATION_GAP')
for token in ['1e309', '1e-1001', '0.1']:
    doc = fixture(); doc['sections']['identity']['value'] = 'TOKEN'
    raw = json.dumps(doc, separators=(',', ':')).replace('"TOKEN"', token)
    add('exact-decimal-' + token, None, 'DECIMAL_DOMAIN_GAP' if token != '0.1' else 'AGREED_SUBSET', raw=raw, exact_decimal=True)
doc = fixture(); doc['sections']['identity']['model'] = 'FICTIONAL_A'; add('sequence-A', doc)
doc = fixture(); doc['profile_id'] = 'B'; add('sequence-B-no-model', doc)
raw = json.dumps(fixture(), separators=(',', ':'))
add('raw-whitespace-over-budget', None, 'RAW_VS_MAP_BOUNDARY', raw=raw + ' '*262145, whitespace=True)
# Compact raw at262144bytes: distinct from Python assess(Map)'s spaced reserialization.
doc = fixture(); doc['sections']['identity'].update({'chunk'+str(i): 'a'*60000 for i in range(4)})
doc['sections']['identity']['padding'] = ''
base = len(json.dumps(doc, separators=(',', ':')).encode())
doc['sections']['identity']['padding'] = 'b'*(262144-base)
add('compact-exact-budget', doc, 'RAW_VS_MAP_BOUNDARY')

rng = random.Random(SEED)
for index in range(128):
    doc = fixture(); choice = rng.randrange(8)
    if choice == 0: doc['sections'][rng.choice(SECTIONS)]['value'] = [rng.randrange(-100, 100), rng.random(), '文🚀']
    elif choice == 1: doc['profile_version'] = rng.choice([1, 2**63-1, 2**63, 1.0, True, -1])
    elif choice == 2: doc['name'] = rng.choice(['x'*128, 'x'*129, '🚀'*128, '', '\u0085'])
    elif choice == 3: doc['sections'].pop(rng.choice(SECTIONS))
    elif choice == 4: doc[rng.choice(['active', 'generation', 'verified'])] = rng.choice([None, True, 1])
    elif choice == 5: doc['created_at'] = doc['updated_at'] = rng.choice(['2026-10-26T00:00:00Z', '2026-10-26T00:00:00+00:60', '2026-10-26T00:00:00.123456Z'])
    elif choice == 6: doc['sections'][rng.choice(SECTIONS)] = rng.choice([None, [], {'unverified_fact': 'fixture'}])
    else: doc['template_id'] = rng.choice([None, 'NONE', 'template.v1', False, '../bad'])
    add('seed-' + str(index), doc)

for item in fixtures:
    item['raw_base64'] = base64.b64encode(item['raw'].encode('utf-8')).decode('ascii')
    item['raw_sha256'] = hashlib.sha256(item['raw'].encode('utf-8')).hexdigest()
(out / 'fixtures.jsonl').write_text(''.join(json.dumps({k: v for k, v in item.items() if k != 'raw'}, ensure_ascii=True) + '\n' for item in fixtures), encoding='utf-8')
classes = out / 'classes'; classes.mkdir()
source_list = out / 'sources.txt'
source_list.write_text('\n'.join('"' + (snapshot / p.relative_to(ROOT)).as_posix() + '"' for p in java_sources), encoding='utf-8')
steps = []
def run(name, command, data=None):
    result = subprocess.run([str(x) for x in command], cwd=ROOT, input=data, capture_output=True, timeout=180)
    (out / (name + '.log')).write_bytes(result.stdout + b'\n--- STDERR ---\n' + result.stderr)
    steps.append({'name': name, 'command': [str(x) for x in command], 'exit_code': result.returncode})
    if result.returncode: raise RuntimeError(name + ' failed: ' + result.stderr.decode(errors='replace'))
    return result.stdout

run('compile', [jdk / 'bin/javac.exe', '--release', '8', '-Xlint:all', '-Werror', '-d', classes, '@' + str(source_list)])
lines = ''.join(('W:' if f['whitespace_map_replay'] else 'B:' if f['exact_decimal_map'] else 'N:') + f['raw_base64'] + '\n' for f in fixtures).encode('ascii')
java = [json.loads(line) for line in run('java-parity', [jdk / 'bin/java.exe', '-Xmx256m', '-cp', classes, 'vn.local.otistx.core.ProfileDocumentParityBridge'], lines).decode('utf-8').splitlines()]
if len(java) != len(fixtures): raise RuntimeError('bridge result count mismatch')
results, unexpected, known = [], [], []
# Recalibrated after the production raw path adopted otistx_profile_json.load (so the
# core string/integer/node guards now reject at the raw tier exactly as Java does, closing
# the former raw-to-structure gaps) and the 19-section envelope (+31 compact bytes).
expected_gaps = {
    'long-string': (False, False, [], False),
    'integer-precision': (False, False, [], False),
    'node-count': (False, False, [], False),
    'finite-large-float': (True, True, ['compiled overrides'], False),
    'exact-decimal-1e309': (True, True, ['compiled overrides'], True),
    'exact-decimal-1e-1001': (False, False, [], True),
    'compact-exact-budget': (True, True, [], False),
}
for item, actual in zip(fixtures, java):
    py = assess(item['raw'])
    try:
        decoded = json.loads(item['raw']); py_map = assess(decoded)
    except (ValueError, TypeError):
        decoded, py_map = None, None
    py_valid = py['status'] == 'STRUCTURALLY_VALID'
    java_valid = actual.get('wire_accepted') and actual.get('status') == 'STRUCTURALLY_VALID'
    differences = []
    if py_valid != bool(java_valid): differences.append('raw-to-structure acceptance')
    if py['activation_allowed'] or actual.get('activation_allowed', False): differences.append('activation permission')
    if actual.get('status') == 'STRUCTURALLY_VALID':
        expected_metadata = {k: str(decoded[k]) if k in ('schema_version', 'profile_version') else decoded[k]
                             for k in ['schema_version', 'profile_id', 'profile_version', 'name', 'created_at', 'updated_at', 'template_id']}
        if actual['normalized_metadata'] != expected_metadata: differences.append('metadata normalization')
        if actual['schema_java_type'] != 'Integer' or actual['version_java_type'] != 'Long': differences.append('Java metadata types')
        if py_valid and 'payload_canonical' in actual:
            if json.loads(actual['payload_canonical']) != decoded['sections']: differences.append('compiled overrides')
        elif py_valid:
            expected = json.dumps(decoded['sections'], sort_keys=True, ensure_ascii=True, separators=(',', ':'))
            if hashlib.sha256(expected.encode()).hexdigest() != actual['payload_sha256']: differences.append('large compiled override hash')
        if actual['platform_validation'] != 'NOT_RUN' or actual['reference_authenticity'] != 'NOT_VERIFIED': differences.append('authority flags')
    map_drift = py_map is not None and actual.get('map_assessed') and ((py_map['status'] == 'STRUCTURALLY_VALID') != (actual.get('status') == 'STRUCTURALLY_VALID'))
    result = {'name': item['name'], 'category': item['category'], 'python_raw': py, 'python_map': py_map,
              'java': actual, 'differences': differences, 'map_boundary_difference': bool(map_drift)}
    observed = (py_valid, bool(java_valid), differences, bool(map_drift))
    if item['name'] in expected_gaps:
        if observed == expected_gaps[item['name']]: known.append(item['name'])
        else: unexpected.append(item['name'] + ': expected-gap behavior changed')
    elif differences or map_drift:
        unexpected.append(item['name'])
    results.append(result)
by_name = {r['name']: r for r in results}
assert 'model' in json.loads(by_name['sequence-A']['java']['payload_canonical'])['identity']
assert 'model' not in json.loads(by_name['sequence-B-no-model']['java']['payload_canonical'])['identity']
whitespace = by_name['raw-whitespace-over-budget']
assert whitespace['python_raw']['status'] == 'STRUCTURALLY_INVALID' and not whitespace['java']['wire_accepted']
assert whitespace['python_map']['status'] == 'STRUCTURALLY_VALID' and whitespace['java']['status'] == 'STRUCTURALLY_VALID'
(out / 'results.json').write_text(json.dumps(results, ensure_ascii=True, indent=2), encoding='utf-8')
class_versions = [struct.unpack('>IHH', path.read_bytes()[:8])[2] for path in classes.rglob('*.class')]
if any(version != 52 for version in class_versions): raise RuntimeError('non Java8 class')
summary = {'kind': 'HOST_CROSS_RUNTIME_STRUCTURE_PARITY_ONLY', 'seed_hex': hex(SEED), 'fixtures': len(fixtures),
           'result': 'UNEXPECTED_DISAGREEMENTS' if unexpected else 'AGREED_SUBSET_PASS_WITH_CLASSIFIED_GAPS',
           'overall_parity': 'PARTIAL_NOT_FULL', 'core_production_changed': False,
           'agreed_subset_fixtures': sum(f['category'] == 'AGREED_SUBSET' for f in fixtures),
           'unexpected_disagreements': unexpected, 'classified_disagreements': known,
           'device_tests': 'NOT_RUN', 'platform_codec': 'NOT_IMPLEMENTED', 'activation_allowed': False,
           'steps': steps, 'python_version': sys.version, 'java8_class_count': len(class_versions),
           'sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*') if p.is_file()}}
(out / 'receipt.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
print(out)
print(json.dumps({k: v for k, v in summary.items() if k not in ('sha256', 'steps')}, indent=2))
if unexpected: raise SystemExit('Unexpected disagreements retained for review')
