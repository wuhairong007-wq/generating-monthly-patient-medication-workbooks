import unittest
import test_disease_specific_plans as helpers
from test_disease_specific_plans import disease_plan, discharge_medication, group, patient, profile


class DeviceMedicationMinimumsTest(unittest.TestCase):
    run_generator = helpers.DiseaseSpecificPlansTest.run_generator

    def spec(self, count):
        plan = disease_plan('出院康复', ['腹腔粘连'], [group(f'g{i}', [discharge_medication(f'测试药{i}')]) for i in range(count)])
        return profile([plan], productType='器械', baseMedication=None,
                       surgeryRules=[{'when':{'diseaseEqualsAny':['腹腔粘连']},'surgeryName':'腹腔粘连松解术'}])

    def test_device_demo_accepts_one_to_five_distinct_disease_medications(self):
        for count in range(7):
            with self.subTest(count=count):
                spec = dict(self.spec(count), simulation=True, allowSimulation=True)
                result, payload = self.run_generator([patient('device-u1', '腹腔粘连')], spec)
                if count in (0, 6):
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('至少需要1' if count == 0 else '超过5', result.stderr)
                    self.assertIsNone(payload)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(payload['records'][0]['combinedMedication']), count)
                    self.assertEqual(payload['meta']['minimumCombinedMedicationCountByUserid'], {'device-u1': 1})
                    self.assertEqual(payload['meta']['minimumDiseaseMedicationCountByUserid'], {'device-u1': 1})

    def test_device_actual_mode_cannot_lower_minimum_even_with_demo_flag(self):
        spec = dict(self.spec(1), simulation=True, allowSimulation=False)
        spec['diseasePlans'][0].update(minimumCombinedMedicationCount=1, minimumDiseaseMedicationCount=1)
        result, payload = self.run_generator([patient('u1', '腹腔粘连')], spec)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('器械联合用药及疾病治疗药均至少3种', result.stderr)
        self.assertIsNone(payload)
