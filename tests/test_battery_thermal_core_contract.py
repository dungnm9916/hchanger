import unittest

from s9tool.rom_compatibility import (
    BASE_HASHES, BATTERY_THERMAL_CORE_CONTRACT, BATTERY_THERMAL_CORE_HASHES,
    GLES20_VERSION_CONTRACT, GLES20_VERSION_HASHES, NATIVE6_GPU_HASHES,
    match_shared_snapshot_components, shared_snapshot_hashes, shared_snapshot_native_hashes)

CORE = 'apex/com.android.art/javalib/core-oj.jar'


class BatteryThermalCoreContractTests(unittest.TestCase):
    def test_only_core_oj_differs_from_gles20_cohort(self):
        changed = {k for k in BATTERY_THERMAL_CORE_HASHES if BATTERY_THERMAL_CORE_HASHES[k] != GLES20_VERSION_HASHES.get(k)}
        self.assertEqual(changed, {CORE})
        self.assertEqual(BATTERY_THERMAL_CORE_HASHES[CORE],
                         '76fb9520725e078a830d9d3c57a4b930cb48fcb9592f496fce74649b07d3d1ec')

    def test_complete_cohort_is_recognised_and_keeps_native_gpu_pins(self):
        cohort = {**BASE_HASHES, **BATTERY_THERMAL_CORE_HASHES}
        self.assertEqual(match_shared_snapshot_components(cohort), BATTERY_THERMAL_CORE_CONTRACT)
        self.assertEqual(shared_snapshot_native_hashes(BATTERY_THERMAL_CORE_CONTRACT), NATIVE6_GPU_HASHES)
        self.assertEqual(shared_snapshot_hashes(BATTERY_THERMAL_CORE_CONTRACT)[CORE], BATTERY_THERMAL_CORE_HASHES[CORE])
        for key in cohort:
            with self.subTest(key=key):
                self.assertIsNone(match_shared_snapshot_components({**cohort, key: '0'*64}))

    def test_rollback_cohort_still_recognised(self):
        cohort = {**BASE_HASHES, **GLES20_VERSION_HASHES}
        self.assertEqual(match_shared_snapshot_components(cohort), GLES20_VERSION_CONTRACT)


if __name__ == '__main__':
    unittest.main()
