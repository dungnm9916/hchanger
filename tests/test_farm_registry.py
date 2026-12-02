"""Farm-wide ID uniqueness registry (Phần 6.2). Host-only; no device/ADB."""
import json
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from s9tool.farm_registry import (FarmRegistry, FarmCollision, audit_rows,
                                   bssid_overlap, _collect, COLUMNS, FIELDS)
from s9tool.ids import generate as gen_ids, validate as validate_ids

TAC = '35123456'


class FarmRegistryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'farm-registry.csv'

    def tearDown(self):
        self.dir.cleanup()

    def test_generate_unique_distinct_and_valid(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        b = reg.generate_unique(TAC, 'p002')
        validate_ids(dict(a))
        validate_ids(dict(b))
        for field in FIELDS:
            self.assertNotEqual(a[field], b[field], field)
        self.assertEqual(sorted(reg.rows), ['p001', 'p002'])

    def test_persistence_round_trip(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        reg.generate_unique(TAC, 'p002')
        reloaded = FarmRegistry(self.path)
        self.assertEqual(sorted(reloaded.rows), ['p001', 'p002'])
        self.assertEqual(reloaded.rows['p001'], {f: a[f] for f in FIELDS})
        # Header must match the guide's column order exactly.
        header = self.path.read_text(encoding='utf-8').splitlines()[0]
        self.assertEqual(header, ','.join(COLUMNS))

    def test_imei_pool_cross_slot_collision(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        candidate = gen_ids(TAC)
        # Force the second slot to reuse p001's first-slot IMEI (still != its own slot1).
        candidate['imei2'] = a['imei1']
        with self.assertRaises(FarmCollision) as ctx:
            reg.register('p002', candidate)
        hit = [c for c in ctx.exception.conflicts if c['field'] == 'imei2']
        self.assertTrue(hit and hit[0]['existing_profile'] == 'p001'
                        and hit[0]['existing_field'] == 'imei1')
        self.assertNotIn('p002', reg.rows)  # rejected, not written

    def test_mac_pool_cross_slot_collision(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        candidate = gen_ids(TAC)
        candidate['mac_bt'] = a['mac_wifi']  # Wi-Fi/BT share one MAC pool
        with self.assertRaises(FarmCollision) as ctx:
            reg.register('p002', candidate)
        self.assertTrue(any(c['field'] == 'mac_bt' and c['existing_field'] == 'mac_wifi'
                            for c in ctx.exception.conflicts))

    def test_audit_mac_match_is_case_insensitive(self):
        # Hand-edited CSV rows may differ only in MAC letter case; still a duplicate.
        a = gen_ids(TAC)
        rows = {'p001': {f: a[f] for f in FIELDS},
                'p002': {f: gen_ids(TAC)[f] for f in FIELDS}}
        rows['p002']['mac_wifi'] = a['mac_bt'].lower()
        collisions = audit_rows(rows)
        self.assertTrue(any(c['namespace'] == 'mac' for c in collisions))

    def test_serial_android_gsf_gaid_collision(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        for field in ('serial', 'android_id', 'gsf_id', 'gaid'):
            candidate = gen_ids(TAC)
            candidate[field] = a[field]
            with self.assertRaises(FarmCollision):
                reg.register('q-' + field, candidate)

    def test_reregister_same_profile_is_idempotent(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        reg.register('p001', a)  # same id, same values -> allowed
        self.assertEqual(reg.rows['p001'], {f: a[f] for f in FIELDS})

    def test_update_profile_must_still_avoid_others(self):
        reg = FarmRegistry(self.path)
        a = reg.generate_unique(TAC, 'p001')
        b = reg.generate_unique(TAC, 'p002')
        updated = gen_ids(TAC)
        updated['serial'] = b['serial']  # p001 cannot take p002's serial
        with self.assertRaises(FarmCollision):
            reg.register('p001', updated)
        # p001 may change to a fresh non-colliding set
        fresh = gen_ids(TAC)
        reg.register('p001', fresh)
        self.assertEqual(reg.rows['p001'], {f: fresh[f] for f in FIELDS})

    def test_register_requires_all_fields(self):
        reg = FarmRegistry(self.path)
        incomplete = gen_ids(TAC)
        del incomplete['gaid']
        with self.assertRaises(KeyError):
            reg.register('p001', incomplete)

    def test_bad_header_rejected(self):
        self.path.write_text('profile_id,imei1\np001,35\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            FarmRegistry(self.path)

    def test_duplicate_profile_id_in_csv_rejected(self):
        row = ['x'] * len(FIELDS)
        body = ','.join(COLUMNS) + '\n' + 'p001,' + ','.join(row) + '\n' + 'p001,' + ','.join(row) + '\n'
        self.path.write_text(body, encoding='utf-8')
        with self.assertRaises(ValueError):
            FarmRegistry(self.path)

    def test_audit_detects_cross_profile_duplicate(self):
        a = gen_ids(TAC)
        b = gen_ids(TAC)
        b['android_id'] = a['android_id']  # planted duplicate
        rows = {'p001': {f: a[f] for f in FIELDS}, 'p002': {f: b[f] for f in FIELDS}}
        collisions = audit_rows(rows)
        self.assertTrue(any(c['namespace'] == 'android_id' for c in collisions))
        clean = {'p001': {f: a[f] for f in FIELDS}, 'p002': {f: gen_ids(TAC)[f] for f in FIELDS}}
        self.assertEqual(audit_rows(clean), [])

    def test_bssid_overlap(self):
        profiles = {
            'p001': {'bssid_list': json.dumps([{'bssid': 'AA:BB:CC:DD:EE:FF'},
                                               {'bssid': '11:22:33:44:55:66'}])},
            'p002': {'bssid_list': json.dumps([{'bssid': 'aa:bb:cc:dd:ee:ff'}])},
            'p003': {'bssid_list': json.dumps([{'bssid': '99:88:77:66:55:44'}])},
        }
        overlaps = bssid_overlap(profiles)
        self.assertEqual(len(overlaps), 1)
        self.assertEqual(overlaps[0]['profile_a'], 'p001')
        self.assertEqual(overlaps[0]['profile_b'], 'p002')
        self.assertEqual(overlaps[0]['bssids'], ['AA:BB:CC:DD:EE:FF'])

    def test_collect_reads_profile_json(self):
        profile = {'schema': 1, 'name': 'máy-01', 'ids': gen_ids(TAC)}
        p = Path(self.dir.name) / 'p1.json'
        p.write_text(json.dumps(profile, ensure_ascii=False), encoding='utf-8')
        profiles = _collect([p])
        self.assertIn('máy-01', profiles)
        self.assertEqual(profiles['máy-01'], profile['ids'])

    def test_collect_rejects_profile_without_ids(self):
        p = Path(self.dir.name) / 'p2.json'
        p.write_text(json.dumps({'schema': 1, 'name': 'x'}), encoding='utf-8')
        with self.assertRaises(ValueError):
            _collect([p])


if __name__ == '__main__':
    unittest.main()
