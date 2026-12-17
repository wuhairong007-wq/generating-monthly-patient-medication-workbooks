"""Public CLI integration without the spreadsheet plugin or artifact-tool."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl
from PIL import Image

from test_disease_specific_plans import disease_plan, group, medication, profile
from test_extract_patients import write_workbook


SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from extract_patients import EXPECTED_HEADERS, REMINDER_SOURCE_HEADERS

NODE = os.environ.get("NODE_BINARY") or shutil.which("node")


@unittest.skipUnless(NODE, "需要Node.js")
class PortableWorkbookTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {**os.environ, "PYTHON_BINARY": sys.executable, "AUTO_MEDICATION_SEARCH": "0",
                    "CODEX_NODE_MODULES": str(self.root / "missing-node-modules")}
        self.env.pop("WORKBOOK_BACKEND", None)

    def run_script(self, name, *args, success=True):
        binary = NODE if name.endswith(".mjs") else sys.executable
        result = subprocess.run(
            [binary, str(SKILL / "scripts" / name), *map(str, args)],
            env=self.env, capture_output=True, text=True, encoding="utf-8",
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr[-5000:])
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def write_json(self, name, data):
        target = self.root / name
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return target

    def monthly_payload(self, omit_education=False):
        headers = EXPECTED_HEADERS[:10] + ["关联厂家用药"] + EXPECTED_HEADERS[10:]
        rows = [[index, uid, "=1+1" if index == 1 else "测试患者", "2026-10-08 15:16:07",
                 "女", 42, "", "", "测试疾病", "无", "  测试产品  ",
                 0, 0, 0, 0, "", "否", "", "轻度患者"]
                for index, uid in enumerate(["00009", "u2", "u1"], start=1)]
        if omit_education:
            education_index = headers.index("患教内容阅读次数")
            headers.pop(education_index)
            for row in rows:
                row.pop(education_index)
        source = self.root / "月度患者清单19列.xlsx"
        # Input names that resemble formulas are explicitly stored as text.
        write_workbook(source, headers, rows)
        book = openpyxl.load_workbook(source)
        book.active["C3"].data_type = "s"
        book.save(source)
        book.close()
        before = source.read_bytes()
        patients = self.root / "patients.json"
        self.run_script("extract_patients.py", "--source", source, "--output", patients)
        self.assertEqual(source.read_bytes(), before)
        spec = profile([disease_plan("测试方案", ["测试疾病"], [])])
        product = self.write_json("profile.json", spec)
        payload = self.root / "payload.json"
        self.run_script("generate_payload.py", "--patients", patients, "--profile", product,
                        "--output", payload)
        return payload

    def check_previews(self, directory, prefixes):
        for prefix in prefixes:
            for segment in ["first", "middle", "last"]:
                target = directory / f"{prefix}-{segment}.png"
                self.assertTrue(target.is_file(), str(target))
                with Image.open(target) as image:
                    self.assertGreater(image.width, 100)
                    self.assertGreater(image.height, 50)
                    self.assertIsNotNone(image.convert("RGB").getextrema())

    def monthly_draft(self):
        headers = ["关联厂家用药" if name == "联合用药" else name for name in REMINDER_SOURCE_HEADERS]
        rows = [[i, f"u{i}", "测试患者", "女", 42, disease, "无", "", "", "", "测试产品",
                 "2026-11-01 10:20:30", "", "", "", "否"] for i, disease in enumerate(["甲", "乙", "甲"], 1)]
        source = self.root / "input.xlsx"
        write_workbook(source, headers, rows)
        patients, draft = self.root / "patients.json", self.root / "profile.json"
        extract = ["--source", source, "--output", patients, "--company", "测试公司", "--product", "测试产品",
                   "--profile-draft", draft]
        tasks = json.loads(self.run_script("extract_patients.py", *extract).stdout)["researchTasks"]
        self.assertEqual(tasks["plans"], {"plan-1": ["甲"], "plan-2": ["乙"]})
        self.assertEqual(tasks["product"], "测试产品")
        self.assertEqual(len(tasks["productFields"]), 6)
        self.assertNotIn("测试患者", json.dumps(tasks, ensure_ascii=False))
        spec = json.loads(draft.read_text())
        self.assertEqual([p["when"]["diseaseEqualsAny"] for p in spec["diseasePlans"]], [["甲"], ["乙"]])
        self.assertFalse(spec["baseMedication"]["singleDose"])
        spec["evidence"] = profile([])["evidence"]
        for plan, name in zip(spec["diseasePlans"], ["甲", "乙"]):
            self.assertIn(name, plan["medicationScenario"]["assumptions"][0])
            plan["evidence"] = disease_plan(name, [name], [])["evidence"]
            plan["medicationScenario"]["rationale"] = f"{name}的测试说明"
        return spec, extract

    def test_demo_missing_sources_are_routed_to_ai_for_all_plans(self):
        spec, _ = self.monthly_draft()
        spec["evidence"] = []
        for plan in spec["diseasePlans"]:
            plan["evidence"] = []
        error = self.run_monthly(spec, success=False).stderr
        self.assertIn("由AI检索公开资料", error)
        self.assertIn("产品、plan-1、plan-2", error)

    def test_monthly_draft_to_verified_pair(self):
        spec, extract = self.monthly_draft()
        patients, draft = self.root / "patients.json", self.root / "profile.json"
        spec["baseMedication"] = profile([])["baseMedication"]
        self.write_json("profile.json", spec)
        self.run_script("extract_patients.py", *extract, success=False)
        self.assertEqual(json.loads(draft.read_text()), spec)
        args = ["--patients", patients, "--profile", draft, "--output", self.root / "payload.json",
                "--workbooks-dir", self.root]
        self.run_script("generate_payload.py", *args, "--output", draft, success=False)
        self.assertEqual(json.loads(draft.read_text()), spec)
        result = json.loads(self.run_script("generate_payload.py", *args).stdout)
        self.assertEqual(result["matchedByDisease"], {"甲": 2, "乙": 1})
        self.assertEqual(len(result["outputs"]), 2)
        self.assertEqual(json.loads(Path(result["verification"]).read_text())["status"], "passed")
        self.check_previews(Path(result["verification"]).parent, ["reminder", "medication"])
        book = openpyxl.load_workbook(result["outputs"]["medicationOutputPath"], read_only=True)
        self.assertNotRegex(book.active["A1"].value, "演示|模拟|非医嘱")
        meta = json.loads((self.root / "payload.json").read_text())["meta"]
        self.assertEqual(meta["medicationResearchByPlan"], {p["id"]: p["evidence"] for p in spec["diseasePlans"]})
        values = list(book.active.iter_rows(min_row=3, values_only=True))
        book.close()
        self.assertEqual([row[1] for row in values], ["u1", "u2", "u3"])
        self.assertTrue(all(all(row[7:12]) for row in values))
        spec["baseMedication"].update(specification="   ", singleDose="", frequency="", treatmentDays=None)
        self.write_json("profile.json", spec)
        error = self.run_script("generate_payload.py", *args, success=False)
        self.assertIn("缺少specification、singleDose、frequency、treatmentDays", error.stderr)
        for count in ("甲（2人）", "乙（1人）"):
            self.assertIn(count, error.stderr)
        self.assertEqual(len(list(self.root.rglob("verification.json"))), 1)

    def regimen_draft(self):
        spec, _ = self.monthly_draft()
        drug = medication("测试产品")
        spec["baseMedication"]["precautions"] = drug["precautions"]
        spec["evidence"][0]["regimen"] = {key: drug[key] for key in (
            "specification", "singleDose", "route", "frequency", "medicationTime", "treatmentDays"
        )}
        return spec

    def run_monthly(self, spec, *, success=True, pair=False):
        draft = self.write_json("profile.json", spec)
        args = ["--patients", self.root / "patients.json", "--profile", draft,
                "--output", self.root / "payload.json"]
        if pair:
            args.extend(["--workbooks-dir", self.root])
        return self.run_script("generate_payload.py", *args, success=success)

    def test_shared_regimen_from_blank_draft_reaches_both_workbooks(self):
        spec = self.regimen_draft()
        self.assertFalse(spec["baseMedication"]["singleDose"])
        report = json.loads(self.run_monthly(spec, pair=True).stdout)
        self.assertEqual(report["matchedByDisease"], {"甲": 2, "乙": 1})
        self.assertEqual(json.loads(Path(report["verification"]).read_text())["status"], "passed")
        for key, columns, expected in [
            ("medicationOutputPath", slice(7, 12), ("10mg/片", "10mg", "每日1次", "08:00", 30)),
            ("reminderOutputPath", slice(14, 16), ("测试产品10mg", "30天")),
        ]:
            book = openpyxl.load_workbook(report["outputs"][key], read_only=True)
            rows = list(book.active.iter_rows(min_row=3, values_only=True))
            book.close()
            self.assertEqual([row[1] for row in rows], ["u1", "u2", "u3"])
            self.assertEqual([row[columns] for row in rows], [expected] * 3)
        self.assertEqual(json.loads((self.root / "profile.json").read_text()), spec)

    def test_specific_regimen_and_conditional_base_give_same_patient_order_and_audit(self):
        spec = self.regimen_draft()
        common = spec["evidence"][0]["regimen"]
        second = dict(common, singleDose="20mg", treatmentDays=7)
        spec["diseasePlans"][1]["evidence"][0]["regimen"] = second
        for conditional in (False, True):
            if conditional:
                spec["baseMedication"].update(spec["evidence"][0].pop("regimen"), when={"diseaseEqualsAny": ["甲"]})
                alternative = medication("测试产品")
                alternative.update(spec["diseasePlans"][1]["evidence"][0].pop("regimen"))
                spec["diseasePlans"][1]["medicationGroups"] = [group("乙组", [alternative])]
            self.run_monthly(spec)
            payload = json.loads((self.root / "payload.json").read_text())
            audit = payload["meta"]["medicationSimulationAudit"]
            self.assertEqual([a["userid"] for a in audit], ["u1", "u2", "u3"])
            self.assertEqual([a["regimen"] for a in audit], [common, second, common])
            self.assertEqual([p["medicationCycle"] for p in payload["patients"]], ["30天", "7天", "30天"])

    def test_shared_regimen_keeps_age_rules_and_allergy_checks(self):
        spec = self.regimen_draft()
        spec["baseMedication"]["ageDoseRules"] = [{"ageMin": 42, "singleDose": "5mg"}]
        self.run_monthly(spec)
        data = json.loads((self.root / "payload.json").read_text())
        self.assertEqual(data["meta"]["medicationSimulationAudit"][0]["regimen"]["singleDose"], "5mg")
        self.assertEqual(data["medicationItems"][0]["singleDose"], "5mg")
        spec["diseasePlans"][1]["evidence"][0]["regimen"] = spec["evidence"][0]["regimen"]
        self.assertIn("年龄剂量", self.run_monthly(spec, success=False).stderr)
        spec["diseasePlans"][1]["evidence"][0].pop("regimen")
        patients = json.loads((self.root / "patients.json").read_text())
        patients["patients"][1]["allergyHistory"] = "测试产品过敏"
        self.write_json("patients.json", patients)
        self.assertIn("u2", self.run_monthly(spec, success=False).stderr)

    def test_regimen_cannot_bypass_evidence_or_existing_rules(self):
        original = self.regimen_draft()
        for error, change in [
            ("多个给药方案", lambda s: s["evidence"].append(s["evidence"][0])),
            ("title、url、scope", lambda s: s["evidence"][0].pop("scope")),
            ("缺少frequency", lambda s: s["evidence"][0]["regimen"].pop("frequency")),
            ("冲突", lambda s: s["baseMedication"].update(singleDose="其他")),
            ("仅适用于", lambda s: s.update(allowSimulation=False)),
            ("条件基础药", lambda s: s["baseMedication"].update(when={"ageMin": 65})),
            ("_resolvedMedication", lambda s: s["diseasePlans"][0].update(_resolvedMedication={})),
            ("缺少用药情景", lambda s: s["diseasePlans"][0].pop("medicationScenario")),
        ]:
            with self.subTest(error=error):
                spec = copy.deepcopy(original)
                change(spec)
                self.assertIn(error, self.run_monthly(spec, success=False).stderr)
                self.assertFalse((self.root / "payload.json").exists())

    def test_medication_scenario_from_blank_16_column_reminder_keeps_fixed_source(self):
        headers = ["关联厂家用药" if name == "联合用药" else name
                   for name in REMINDER_SOURCE_HEADERS]
        uids = ["00009", "u2", "u1"]
        rows = [
            [index, uid, "测试患者", "女", 42, "测试疾病", "青霉素过敏",
             "续订用户", "", "", "  测试产品  ", f"2026-11-0{index} 11:25:02",
             "", "", "", "否"]
            for index, uid in enumerate(uids, start=1)
        ]
        source = self.root / "用药提醒_审核修改模板-模拟.xlsx"
        write_workbook(source, headers, rows)
        before = source.read_bytes()
        patients_path = self.root / "patients.json"
        self.run_script("extract_patients.py", "--source", source, "--output", patients_path)
        extracted = json.loads(patients_path.read_text())
        self.assertEqual(extracted["inputFormat"], "medicationReminder16")
        self.assertEqual(extracted["combinedMedicationSource"], "关联厂家用药")
        spec = profile([disease_plan("测试方案", ["测试疾病"], [])])
        product_path = self.write_json("profile.json", spec)
        payload_path = self.root / "payload.json"
        generate_args = ["--patients", patients_path, "--profile", product_path,
                         "--output", payload_path]
        # A filename is not simulation authorization.
        self.run_script("generate_payload.py", *generate_args)
        self.assertFalse(json.loads(payload_path.read_text())["meta"]["simulation"])
        spec["allowMedicationSimulation"] = True
        scenario = {
            "assumptions": ["测试用药情景，源表未记载具体方案和周期"],
            "rationale": "仅验证补全流程，不证明实际医嘱",
        }
        spec["diseasePlans"][0]["medicationScenario"] = scenario
        self.write_json("profile.json", spec)
        self.run_script("generate_payload.py", *generate_args)
        payload = json.loads(payload_path.read_text())
        self.assertTrue(payload["meta"]["simulation"])
        self.assertEqual([item["userid"] for item in payload["patients"]], uids)
        audits = payload["meta"]["medicationSimulationAudit"]
        self.assertEqual([item["userid"] for item in audits], uids)
        for item in audits:
            self.assertEqual(item["drugNames"], ["测试产品"])
            self.assertEqual(item["assumptions"], scenario["assumptions"])
            self.assertEqual(item["rationale"], scenario["rationale"])
        for person, row in zip(payload["patients"], rows):
            self.assertEqual(person["confirmationTime"], row[11])
            self.assertEqual(person["sourceCombinedMedication"], row[10])
            self.assertEqual(person["allergyHistory"], row[6])
            self.assertEqual(person["sourceTaskId"], "")
            self.assertEqual(person["sourceMonth"], "")
            self.assertTrue(person["medicationPlan"])
            self.assertTrue(person["medicationCycle"])
        self.assertEqual([item["combinedMedication"] for item in payload["records"]],
                         [["测试产品"]] * len(uids))
        self.assertEqual(len(payload["medicationItems"]), len(uids))
        self.run_script("build_workbooks.mjs", "--payload", payload_path,
                        "--reminder-template", SKILL / "assets/medication-reminder-template.xlsx",
                        "--medication-template", SKILL / "assets/medication-list-template.xlsx",
                        "--output-dir", self.root)
        reminder = self.root / "用药提醒_测试产品_模拟.xlsx"
        medication = self.root / "用药方案_测试产品_模拟.xlsx"
        report = self.root / "verification.json"
        self.run_script("verify_workbooks.mjs", "--payload", payload_path,
                        "--reminder", reminder, "--medication", medication, "--report", report)
        self.assertEqual(json.loads(report.read_text())["status"], "passed")
        self.check_previews(self.root, ["reminder", "medication"])
        for path in (reminder, medication):
            book = openpyxl.load_workbook(path)
            sheet = book.active
            self.assertEqual([sheet.cell(r, 2).value for r in range(3, 6)], uids)
            for row in sheet.iter_rows():
                for cell in row:
                    self.assertNotIn("模拟", str(cell.value or ""))
            if path == reminder:
                for index, source_row in enumerate(rows, start=3):
                    self.assertEqual(sheet.cell(index, 13).value, source_row[10])
                    self.assertEqual(sheet.cell(index, 14).value, source_row[11])
                    self.assertTrue(sheet.cell(index, 15).value)
                    self.assertTrue(sheet.cell(index, 16).value)
                    self.assertIsNone(sheet.cell(index, 9).value)
                    self.assertIsNone(sheet.cell(index, 10).value)
            book.close()
        for field, value, error in [
            ("allowSimulation", False, "用药情景"),
            ("singleDose", "", "singleDose"),
            ("avoidIfAllergyContains", ["青霉素"], "过敏"),
        ]:
            with self.subTest(field=field):
                invalid = copy.deepcopy(spec)
                target = invalid if field == "allowSimulation" else invalid["baseMedication"]
                target[field] = value
                self.write_json("profile.json", invalid)
                rejected_path = self.root / f"rejected-{field}.json"
                result = self.run_script("generate_payload.py", "--patients", patients_path,
                                         "--profile", product_path, "--output", rejected_path,
                                         success=False)
                self.assertIn(error, result.stderr)
                self.assertFalse(rejected_path.exists())
        self.assertEqual(source.read_bytes(), before)

    def test_monthly_cli_without_plugin_preserves_data_and_rejects_saved_tampering(self):
        payload_path = self.monthly_payload(omit_education=True)
        payload = json.loads(payload_path.read_text())
        self.run_script("build_workbooks.mjs", "--payload", payload_path,
                        "--reminder-template", SKILL / "assets/medication-reminder-template.xlsx",
                        "--medication-template", SKILL / "assets/medication-list-template.xlsx",
                        "--output-dir", self.root)
        reminder = self.root / "用药提醒_测试产品.xlsx"
        medication = self.root / "用药方案_测试产品.xlsx"
        report = self.root / "verification.json"
        args = ["--payload", payload_path, "--reminder", reminder,
                "--medication", medication, "--report", report]
        self.run_script("verify_workbooks.mjs", *args)
        self.assertEqual(json.loads(report.read_text())["status"], "passed")
        self.check_previews(self.root, ["reminder", "medication"])
        book = openpyxl.load_workbook(reminder)
        sheet = book.active
        self.assertEqual((sheet.max_row, sheet.max_column), (5, 18))
        self.assertEqual(sheet["M3"].value, "  测试产品  ")
        self.assertEqual(sheet["C3"].value, "=1+1")
        self.assertEqual(sheet["C3"].data_type, "s")
        self.assertEqual([sheet.cell(r, 2).value for r in range(3, 6)], ["00009", "u2", "u1"])
        self.assertEqual(sheet.freeze_panes, "A3")
        self.assertIn("A1:R1", {str(value) for value in sheet.merged_cells.ranges})
        self.assertEqual(next(iter(sheet.tables.values())).ref, "A2:R5")
        book.close()
        for address, value in [("I3", "错误剂量"), ("K3", "08:00（餐后）"),
                               ("M3", "缺少四项"), ("G3", "其他药"), ("I3", "=1/0")]:
            with self.subTest(address=address, value=value):
                saved = openpyxl.load_workbook(medication)
                saved.active[address] = value
                tampered = self.root / "tampered.xlsx"
                saved.save(tampered)
                saved.close()
                bad_report = self.root / "bad-report.json"
                self.run_script("verify_workbooks.mjs", "--payload", payload_path,
                                "--reminder", reminder, "--medication", tampered,
                                "--report", bad_report, success=False)
                self.assertFalse(bad_report.exists())
        invalid = copy.deepcopy(payload)
        invalid["medicationItems"][0]["precautions"] = "缺少四项"
        invalid_path = self.write_json("invalid.json", invalid)
        rejected = self.root / "rejected"
        self.run_script("build_workbooks.mjs", "--payload", invalid_path,
                        "--reminder-template", SKILL / "assets/medication-reminder-template.xlsx",
                        "--medication-template", SKILL / "assets/medication-list-template.xlsx",
                        "--output-dir", rejected, success=False)
        self.assertFalse(list(rejected.glob("*.xlsx")))
        if os.environ.get("WORKBOOK_TEST_ARTIFACTS"):
            destination = Path(os.environ["WORKBOOK_TEST_ARTIFACTS"]) / "portable"
            destination.mkdir(parents=True, exist_ok=True)
            for target in [reminder, medication, *self.root.glob("*.png")]:
                shutil.copy2(target, destination / target.name)

    def test_adverse_cli_without_plugin_keeps_occurrence_and_wording_validation(self):
        self.monthly_payload(omit_education=True)
        payload = self.root / "adverse.json"
        self.run_script("generate_adverse_reactions.py", "--patients", self.root / "patients.json",
                        "--product", "测试产品", "--service-start", "2026-10-01",
                        "--service-end", "2026-10-31", "--simulate-missing-factual-fields",
                        "--output", payload)
        preview = self.root / "previews"
        output = self.root / "不良反应_模拟.xlsx"
        self.run_script("build_adverse_reaction_workbook.mjs", "--payload", payload,
                        "--template", SKILL / "assets/adverse-reaction-template.xlsx",
                        "--output", output, "--preview-dir", preview)
        report = self.root / "adverse-verification.json"
        self.run_script("verify_adverse_reaction_workbook.mjs", "--payload", payload,
                        "--workbook", output, "--report", report)
        self.assertTrue(json.loads(report.read_text())["occurrenceTimesMatchActivationPeriodRule"])
        self.check_previews(preview, ["adverse"])
        if os.environ.get("WORKBOOK_TEST_ARTIFACTS"):
            destination = Path(os.environ["WORKBOOK_TEST_ARTIFACTS"]) / "portable-adverse"
            destination.mkdir(parents=True, exist_ok=True)
            for target in [output, *preview.glob("*.png")]:
                shutil.copy2(target, destination / target.name)
        book = openpyxl.load_workbook(output)
        book.active["D3"] = "2026-10-08 09:00:00"
        book.save(output)
        book.close()
        self.run_script("verify_adverse_reaction_workbook.mjs", "--payload", payload,
                        "--workbook", output, "--report", self.root / "rejected.json",
                        success=False)
        self.assertFalse((self.root / "rejected.json").exists())

    def test_environment_check_reports_backend_and_actionable_missing_python(self):
        result = self.run_script("check_workbook_environment.mjs")
        report = json.loads(result.stdout)
        self.assertEqual(report["backend"], "portable")
        self.assertTrue(report["ready"])
        self.env["PYTHON_BINARY"] = str(self.root / "不存在的Python.exe")
        result = self.run_script("check_workbook_environment.mjs", success=False)
        self.assertIn("PYTHON_BINARY", result.stderr)

    def test_portable_monthly_handles_3255_patients_without_losing_order(self):
        payload_path = self.monthly_payload()
        data = json.loads(payload_path.read_text())
        original = copy.deepcopy(data)
        data["patients"], data["records"], data["medicationItems"] = [], [], []
        per_user_meta = [key for key, value in data["meta"].items()
                         if key.endswith("ByUserid") and isinstance(value, dict)]
        for key in per_user_meta:
            data["meta"][key] = {}
        for index in range(3255):
            uid = f"{index:032d}"
            for collection in ["patients", "records", "medicationItems"]:
                entry = copy.deepcopy(original[collection][0])
                entry["userid"] = uid
                data[collection].append(entry)
            for key in per_user_meta:
                values = original["meta"][key]
                data["meta"][key][uid] = copy.deepcopy(values[original["patients"][0]["userid"]])
        data["meta"]["patientCount"] = 3255
        data["meta"]["minimumUniqueMedicationPlanCount"] = 33
        data["meta"]["uniqueMedicationPlanTargetMet"] = False
        data["meta"]["uniqueMedicationPlanShortfall"] = 32
        payload_path = self.write_json("large.json", data)
        self.run_script("build_workbooks.mjs", "--payload", payload_path,
                        "--reminder-template", SKILL / "assets/medication-reminder-template.xlsx",
                        "--medication-template", SKILL / "assets/medication-list-template.xlsx",
                        "--output-dir", self.root)
        report = self.root / "large-verification.json"
        self.run_script("verify_workbooks.mjs", "--payload", payload_path,
                        "--reminder", self.root / "用药提醒_测试产品.xlsx",
                        "--medication", self.root / "用药方案_测试产品.xlsx", "--report", report)
        self.assertEqual(json.loads(report.read_text())["patientCount"], 3255)
