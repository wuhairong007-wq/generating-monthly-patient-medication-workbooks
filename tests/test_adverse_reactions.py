import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "generate_adverse_reactions.py"
BUILDER = SKILL_DIR / "scripts" / "build_adverse_reaction_workbook.mjs"
VERIFIER = SKILL_DIR / "scripts" / "verify_adverse_reaction_workbook.mjs"
TEMPLATE = SKILL_DIR / "assets" / "adverse-reaction-template.xlsx"
NODE = os.environ.get("CODEX_NODE") or shutil.which("node")
NODE_MODULES = os.environ.get("CODEX_NODE_MODULES")


def patient(
    userid,
    tag,
    *,
    disease="脑梗死",
    activated="2026-04-10 10:00:00",
    gender="男",
    age=60,
    allergy="无",
):
    return {
        "sequence": 1,
        "userid": userid,
        "patientName": f"患者{userid}",
        "activateTime": activated,
        "gender": gender,
        "age": age,
        "disease": disease,
        "allergyHistory": allergy,
        "adverseEvent": "否",
        "adverseEventGrade": "",
        "patientTags": tag,
    }


def extracted(patients):
    return {
        "source": "/tmp/月度患者清单.xlsx",
        "title": "2026-04-月度患者清单",
        "headers": [],
        "patients": patients,
        "summary": {
            "patientCount": len(patients),
            "distinctUseridCount": len({item["userid"] for item in patients}),
            "activationMonths": {"2026-04": len(patients)},
        },
    }


class AdverseReactionGeneratorTest(unittest.TestCase):
    def run_generator(
        self, patients, product="血栓通胶囊", include_product=True,
        service_start="2026-04-01", service_end="2026-04-30",
        simulate_missing=True,
    ):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            patients_path = temp / "patients.json"
            output_path = temp / "adverse-reactions.json"
            patients_path.write_text(json.dumps(extracted(patients), ensure_ascii=False), encoding="utf-8")
            command = [
                sys.executable,
                str(SCRIPT),
                "--patients",
                str(patients_path),
                "--output",
                str(output_path),
            ]
            if include_product:
                command.extend(["--product", product])
            if service_start is not None:
                command.extend(["--service-start", service_start])
            if service_end is not None:
                command.extend(["--service-end", service_end])
            if simulate_missing:
                command.append("--simulate-missing-factual-fields")
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=False,
            )
            payload = json.loads(output_path.read_text(encoding="utf-8")) if output_path.exists() else None
            return result, payload

    def test_missing_outcome_and_remark_are_simulated_as_nonempty_plain_text(self):
        result, payload = self.run_generator([
            patient(tag, tag) for tag in ["轻度患者", "中度患者", "重度患者"]
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        for record in payload["records"]:
            self.assertTrue(record["treatmentOutcome"])
            self.assertTrue(record["remark"])
            self.assertNotRegex(record["treatmentOutcome"] + record["remark"], r"模拟|虚构|情景生成|示例")
            self.assertEqual(set(record["simulatedFields"]), {"treatmentOutcome", "remark"})
        self.assertTrue(payload["meta"]["simulation"])

    def test_missing_outcome_and_remark_require_explicit_simulation_authorization(self):
        result, payload = self.run_generator(
            [patient("missing-facts", "轻度患者")],
            simulate_missing=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(payload)
        self.assertIn("缺少实际记录时需显式启用情景补全", result.stderr)

    def test_preserves_actual_outcome_and_factual_remark(self):
        source = patient("facts", "中度患者")
        source.update(
            treatmentOutcome="休息后头晕减轻，复访时未再出现。",
            remark="患者已完成本次电话随访。",
        )
        result, payload = self.run_generator([source])
        self.assertEqual(result.returncode, 0, result.stderr)
        for field in ("treatmentOutcome", "remark"):
            self.assertEqual(payload["records"][0][field], source[field])

    def test_rejects_uncertainty_plans_and_source_descriptions_in_factual_fields(self):
        for field, value in [
            ("treatmentOutcome", "观察是否出现头晕。"),
            ("treatmentOutcome", "后续随访记录症状变化。"),
            ("treatmentOutcome", "症状可能好转。"),
            ("remark", "源表AE为“否”。"),
            ("remark", "原始Excel未记录本次事件。"),
            ("remark", "非已证实事件。"),
            ("remark", "是否出现不良反应尚未明确。"),
            ("remark", {"text": "患者已完成随访"}),
        ]:
            with self.subTest(field=field, value=value):
                source = {**patient("invalid-facts", "重度患者"), field: value}
                result, payload = self.run_generator([source])
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                self.assertIn("invalid-facts", result.stderr)
                self.assertIn(field, result.stderr)

    def test_null_factual_fields_are_simulated_when_authorized(self):
        source = {**patient("null-facts", "轻度患者"), "treatmentOutcome": None, "remark": None}
        result, payload = self.run_generator([source])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(payload["records"][0]["treatmentOutcome"])
        self.assertTrue(payload["records"][0]["remark"])

    def test_filters_target_tags_and_preserves_userid_order(self):
        result, payload = self.run_generator(
            [
                patient("u0", "无"),
                patient("u1", "轻度患者"),
                patient("u2", "中度患者"),
                patient("u3", "重度患者"),
            ]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([item["userid"] for item in payload["records"]], ["u1", "u2", "u3"])
        self.assertEqual([item["userid"] for item in payload["sourcePatients"]], ["u1", "u2", "u3"])
        self.assertEqual(payload["meta"]["sourcePatientCount"], 4)
        self.assertEqual(payload["meta"]["targetPatientCount"], 3)
        self.assertEqual(payload["meta"]["productName"], "血栓通胶囊")

    def test_requires_nonempty_product_name(self):
        missing_result, missing_payload = self.run_generator(
            [patient("u1", "中度患者")], include_product=False
        )
        blank_result, blank_payload = self.run_generator(
            [patient("u1", "中度患者")], product="   "
        )

        self.assertNotEqual(missing_result.returncode, 0)
        self.assertIsNone(missing_payload)
        self.assertIn("--product", missing_result.stderr)
        self.assertNotEqual(blank_result.returncode, 0)
        self.assertIsNone(blank_payload)
        self.assertIn("产品名称不能为空", blank_result.stderr)

    def test_maps_grade_and_manual_intervention_from_patient_tag(self):
        result, payload = self.run_generator(
            [
                patient("u1", "轻度患者"),
                patient("u2", "中度患者"),
                patient("u3", "重度患者"),
            ]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["records"][0]["severityGrade"], "轻度")
        self.assertEqual(payload["records"][0]["manualIntervention"], "否")
        self.assertEqual(payload["records"][1]["severityGrade"], "中度")
        self.assertEqual(payload["records"][1]["manualIntervention"], "否")
        self.assertEqual(payload["records"][2]["severityGrade"], "重度")
        self.assertEqual(payload["records"][2]["manualIntervention"], "是")

    def test_time_follows_activation_within_service_period_and_is_deterministic(self):
        patients = [patient("stable-user", "中度患者", activated="2026-04-01 01:00:00")]

        first_result, first = self.run_generator(patients)
        second_result, second = self.run_generator(patients)

        self.assertEqual(first_result.returncode, 0, first_result.stderr)
        self.assertEqual(second_result.returncode, 0, second_result.stderr)
        self.assertEqual(first["records"], second["records"])
        occurrence = datetime.fromisoformat(first["records"][0]["occurrenceTime"])
        activation = datetime.fromisoformat(patients[0]["activateTime"])
        self.assertGreater(occurrence, activation)
        self.assertEqual(occurrence.date(), datetime(2026, 4, 2).date())
        self.assertGreaterEqual(occurrence.time(), datetime.strptime("12:00:00", "%H:%M:%S").time())
        self.assertLessEqual(occurrence.time(), datetime.strptime("21:59:59", "%H:%M:%S").time())
        self.assertEqual(first["meta"]["servicePeriod"], {"start": "2026-04-01", "end": "2026-04-30"})

    def test_morning_activation_uses_next_day_afternoon_window(self):
        patients = [
            patient(f"morning-window-{index}", "中度患者", activated="2026-04-01 11:59:59")
            for index in range(100)
        ]
        result, payload = self.run_generator(patients)
        self.assertEqual(result.returncode, 0, result.stderr)
        for record in payload["records"]:
            occurrence = datetime.fromisoformat(record["occurrenceTime"])
            self.assertEqual(occurrence.date(), datetime(2026, 4, 2).date())
            self.assertGreaterEqual(occurrence.time(), datetime.strptime("12:00:00", "%H:%M:%S").time())
            self.assertLessEqual(occurrence.time(), datetime.strptime("21:59:59", "%H:%M:%S").time())

    def test_afternoon_activation_uses_two_days_later_morning_window(self):
        patients = [
            patient(f"afternoon-window-{index}", "中度患者", activated="2026-04-01 12:00:00")
            for index in range(100)
        ]
        result, payload = self.run_generator(patients)
        self.assertEqual(result.returncode, 0, result.stderr)
        for record in payload["records"]:
            occurrence = datetime.fromisoformat(record["occurrenceTime"])
            self.assertEqual(occurrence.date(), datetime(2026, 4, 3).date())
            self.assertGreaterEqual(occurrence.time(), datetime.strptime("07:30:00", "%H:%M:%S").time())
            self.assertLessEqual(occurrence.time(), datetime.strptime("11:59:59", "%H:%M:%S").time())

    def test_requires_both_service_dates(self):
        for options, flag in [
            ({"service_start": None}, "--service-start"),
            ({"service_end": None}, "--service-end"),
        ]:
            with self.subTest(flag=flag):
                result, payload = self.run_generator([patient("u1", "中度患者")], **options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                self.assertIn(flag, result.stderr)

    def test_rejects_invalid_or_reversed_service_period(self):
        for start, end in [
            ("", "2026-04-30"), ("2026-02-30", "2026-04-30"),
            ("2026-4-01", "2026-04-30"), ("2026-04-01", "2026-04-31"),
            ("2026-04-01T00:00:00", "2026-04-30"), ("2026-05-01", "2026-04-30"),
        ]:
            with self.subTest(start=start, end=end):
                result, payload = self.run_generator(
                    [patient("u1", "中度患者")], service_start=start, service_end=end,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                self.assertIn("服务周期", result.stderr)

    def test_occurrences_respect_patient_windows_across_months(self):
        patients = [
            patient(f"window-{index}", "中度患者", activated=activation)
            for index, activation in enumerate([
                "2026-07-30 11:59:59", "2026-07-31 12:00:00",
                "2026-08-01 11:00:00", "2026-08-13 21:59:59",
            ] * 25)
        ]
        result, payload = self.run_generator(
            patients, service_start="2026-07-31", service_end="2026-08-15",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected_dates = ["2026-07-31", "2026-08-02", "2026-08-02", "2026-08-15"] * 25
        for source, record, expected_date in zip(patients, payload["records"], expected_dates):
            occurrence = datetime.fromisoformat(record["occurrenceTime"])
            self.assertGreater(occurrence, datetime.fromisoformat(source["activateTime"]))
            self.assertEqual(occurrence.date().isoformat(), expected_date)
            self.assertGreaterEqual(occurrence, datetime(2026, 7, 31))
            self.assertLessEqual(occurrence, datetime(2026, 8, 15, 23, 59, 59))

    def test_fixed_target_date_cannot_be_clamped_to_service_period(self):
        result, payload = self.run_generator(
            [patient("last-second", "重度患者", activated="2026-08-15 21:59:58")],
            service_start="2026-08-15", service_end="2026-08-15",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(payload)
        for expected in ["last-second", "激活时间", "目标", "2026-08-17", "服务周期"]:
            self.assertIn(expected, result.stderr)

    def test_rejects_patients_without_available_time_in_service_period(self):
        for activation in ["2026-08-15 10:00:00", "2026-08-14 12:00:00"]:
            with self.subTest(activation=activation):
                result, payload = self.run_generator(
                    [patient("valid-user", "轻度患者", activated="2026-08-01 10:00:00"),
                     patient("blocked-user", "中度患者", activated=activation)],
                    service_start="2026-08-01", service_end="2026-08-15",
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                for expected in ["blocked-user", "服务周期", "激活时间", "目标", "2026-08-16"]:
                    self.assertIn(expected, result.stderr)

    def test_rejects_missing_or_invalid_activation(self):
        for activation in ["", "invalid", "2026-02-30 10:00:00", None]:
            with self.subTest(activation=activation):
                result, payload = self.run_generator([patient("bad-activation", "中度患者", activated=activation)])
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(payload)
                self.assertIn("bad-activation", result.stderr)
                self.assertIn("激活时间", result.stderr)

    def test_uses_only_allowed_discovery_methods_and_blank_followup(self):
        result, payload = self.run_generator(
            [patient("u1", "中度患者"), patient("u2", "重度患者")]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(
            all(
                item["discoveryMethod"] in {"AI用药随访发现", "患者自评反馈"}
                for item in payload["records"]
            )
        )
        self.assertTrue(all(item["followupRecord"] == "" for item in payload["records"]))

    def test_records_include_required_structured_fields_and_optional_factual_strings(self):
        result, payload = self.run_generator([patient("u1", "中度患者")])

        self.assertEqual(result.returncode, 0, result.stderr)
        required = {
            "userid",
            "symptomDescription",
            "severityGrade",
            "treatmentMeasures",
            "treatmentOutcome",
            "remark",
        }
        record = payload["records"][0]
        self.assertTrue(required.issubset(record))
        self.assertTrue(all(isinstance(record[field], str) for field in required))
        self.assertTrue(all(record[field] for field in required - {"treatmentOutcome", "remark"}))

    def test_symptom_description_includes_disease_and_exact_age(self):
        patients = [
            patient("brain-58", "中度患者", disease="脑梗死", age=58),
            patient("heart-76", "重度患者", disease="冠心病心绞痛", age=76),
        ]

        result, payload = self.run_generator(patients)

        self.assertEqual(result.returncode, 0, result.stderr)
        for source, record in zip(patients, payload["records"]):
            self.assertIn(source["disease"], record["symptomDescription"])
            self.assertIn(f"{source['age']}岁", record["symptomDescription"])

    def test_symptom_description_uses_age_band_context(self):
        patients = [
            patient("age-58", "中度患者", age=58),
            patient("age-68", "中度患者", age=68),
            patient("age-78", "中度患者", age=78),
        ]

        result, payload = self.run_generator(patients)

        self.assertEqual(result.returncode, 0, result.stderr)
        descriptions = [item["symptomDescription"] for item in payload["records"]]
        self.assertIn("中年阶段", descriptions[0])
        self.assertIn("老年阶段", descriptions[1])
        self.assertIn("高龄阶段", descriptions[2])

    def test_symptom_descriptions_are_varied_within_same_disease_and_age(self):
        patients = [
            patient(f"same-cohort-{index:02d}", "中度患者", disease="脑梗死", age=66)
            for index in range(24)
        ]

        result, payload = self.run_generator(patients)

        self.assertEqual(result.returncode, 0, result.stderr)
        descriptions = {item["symptomDescription"] for item in payload["records"]}
        self.assertGreaterEqual(len(descriptions), 12)

    def test_content_is_product_and_disease_sensitive_with_required_outcomes(self):
        result, payload = self.run_generator(
            [
                patient("u1", "中度患者", disease="脑梗死"),
                patient("u2", "中度患者", disease="冠心病心绞痛"),
            ]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        first, second = payload["records"]
        self.assertNotEqual(first["symptomDescription"], second["symptomDescription"])
        self.assertNotEqual(first["treatmentMeasures"], second["treatmentMeasures"])
        self.assertTrue(first["treatmentOutcome"])
        self.assertTrue(second["treatmentOutcome"])
        for record in payload["records"]:
            self.assertNotIn("血栓通胶囊", record["symptomDescription"])
            self.assertNotIn("血栓通胶囊", record["medicationRelationship"])
            self.assertNotIn("血栓通", record["medicationRelationship"])
            self.assertIn("用药", record["medicationRelationship"])
            self.assertNotIn("结构化草案：", record["symptomDescription"])
            self.assertNotIn("人工审核草案：", record["remark"])
            self.assertNotIn("草案", record["symptomDescription"])
            self.assertNotIn("草案", record["remark"])
            self.assertNotRegex(record["treatmentMeasures"], r"停药|减量|加用|继续原方案")
            self.assertTrue(record["treatmentOutcome"])
            self.assertNotRegex(record["treatmentOutcome"], r"痊愈|恢复正常|模拟|虚构|情景生成|示例")
            self.assertLessEqual(len(record["treatmentOutcome"]), 160)

    def test_mild_records_do_not_use_manual_verification_wording(self):
        result, payload = self.run_generator(
            [
                patient("mild", "轻度患者"),
                patient("medium", "中度患者"),
                patient("severe", "重度患者"),
            ]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        mild = next(record for record in payload["records"] if record["severityGrade"] == "轻度")
        for field in ("symptomDescription", "medicationRelationship", "treatmentMeasures"):
            self.assertNotRegex(mild[field], r"人工(?:核实|复核|确认|审核)")

    def test_generated_narratives_exclude_pending_verification_for_all_severities(self):
        result, payload = self.run_generator([
            patient("mild", "轻度患者"),
            patient("medium", "中度患者"),
            patient("severe", "重度患者"),
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        for record in payload["records"]:
            for field in (
                "symptomDescription", "medicationRelationship", "treatmentMeasures",
                "treatmentOutcome", "remark",
            ):
                with self.subTest(severity=record["severityGrade"], field=field):
                    self.assertNotRegex(
                        record[field],
                        r"核对|核实|复核|尚待确认|尚不明确|未提供|待随访",
                    )
            self.assertTrue(record["treatmentOutcome"])
            self.assertNotRegex(record["treatmentOutcome"], r"已经|已好转|已痊愈|已恢复|模拟|虚构|情景生成|示例")

    def test_relationship_analysis_excludes_promoted_product_name_and_shorthand(self):
        result, payload = self.run_generator(
            [
                patient("mild", "轻度患者"),
                patient("medium", "中度患者"),
                patient("severe", "重度患者"),
            ],
            product="注射用胰蛋白酶",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        for record in payload["records"]:
            self.assertNotIn("注射用胰蛋白酶", record["medicationRelationship"])
            self.assertNotIn("胰蛋白酶", record["medicationRelationship"])

    def test_symptom_descriptions_exclude_product_information_for_all_target_tags(self):
        patients = [patient(f"u{index}", tag) for index, tag in enumerate(
            ["轻度患者", "中度患者", "重度患者"]
        )]
        descriptions_by_product = []
        for product in ["血栓通胶囊", "双歧杆菌四联活菌片(思连康)", "注射用糜蛋白酶"]:
            with self.subTest(product=product):
                result, payload = self.run_generator(patients, product=product)
                self.assertEqual(result.returncode, 0, result.stderr)
                descriptions = []
                for source, record in zip(patients, payload["records"]):
                    description = record["symptomDescription"]
                    self.assertNotIn(product, description)
                    self.assertNotIn("思连康", description)
                    self.assertNotIn("双歧杆菌四联活菌片", description)
                    self.assertIn(source["disease"], description)
                    self.assertIn(f"{source['age']}岁", description)
                    self.assertNotIn(product, record["medicationRelationship"])
                    self.assertNotIn("思连康", record["medicationRelationship"])
                    self.assertNotIn("双歧杆菌四联活菌片", record["medicationRelationship"])
                    descriptions.append(description)
                descriptions_by_product.append(descriptions)
        self.assertTrue(all(items == descriptions_by_product[0] for items in descriptions_by_product))

    def test_notes_do_not_derive_facts_from_demographics_or_source_ae(self):
        result, payload = self.run_generator(
            [
                patient(
                    "u1",
                    "重度患者",
                    disease="冠心病心绞痛",
                    gender="女",
                    age=72,
                    allergy="青霉素过敏",
                )
            ]
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        remark = payload["records"][0]["remark"]
        self.assertTrue(remark)

    def test_rejects_input_without_any_target_tag(self):
        result, payload = self.run_generator(
            [patient("u0", "无"), patient("u1", "未知标签")]
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(payload)
        self.assertIn("患者标签中没有轻度患者、中度患者或重度患者", result.stderr)


@unittest.skipUnless(NODE and NODE_MODULES, "需要CODEX_NODE和CODEX_NODE_MODULES运行工作簿测试")
class AdverseReactionWorkbookTest(unittest.TestCase):
    def test_builds_and_independently_verifies_workbook(self):
        source_patients = [
            patient("u1", "中度患者", disease="脑梗死"),
            patient(
                "u2", "重度患者", disease="冠心病心绞痛", gender="女", age=72,
                activated="2026-04-10 12:00:00",
            ),
        ]
        records = [
            {
                "userid": "u1",
                "disease": "脑梗死",
                "occurrenceTime": "2026-04-11 12:00:00",
                "discoveryMethod": "AI用药随访发现",
                "symptomDescription": "患者60岁，基础疾病为脑梗死。症状观察重点为头晕及乏力。",
                "severityGrade": "中度",
                "medicationRelationship": "上述表现与用药时间可能存在先后关联，不能据此确认因果关系。",
                "treatmentMeasures": "建议联系医师评估症状和当前用药，不自行调整用药。",
                "treatmentOutcome": "本次处理后症状情况已记录。",
                "manualIntervention": "否",
                "followupRecord": "",
                "remark": "已记录本次症状情况。",
            },
            {
                "userid": "u2",
                "disease": "冠心病心绞痛",
                "occurrenceTime": "2026-04-12 11:59:59",
                "discoveryMethod": "患者自评反馈",
                "symptomDescription": "患者72岁，基础疾病为冠心病心绞痛。症状观察重点为乏力及胃部不适。",
                "severityGrade": "重度",
                "medicationRelationship": "上述表现与用药时间可能存在先后关联，不能据此确认因果关系。",
                "treatmentMeasures": "建议尽快人工干预并联系医师评估当前用药，出现紧急情况及时就医，不自行调整用药。",
                "treatmentOutcome": "就诊处理后症状减轻。",
                "manualIntervention": "是",
                "followupRecord": "",
                "remark": "患者已完成本次电话随访。",
            },
        ]
        payload = {
            "meta": {
                "source": "/tmp/月度患者清单.xlsx",
                "sourceTitle": "测试清单",
                "sourcePatientCount": 2,
                "targetPatientCount": 2,
                "targetTags": ["中度患者", "重度患者"],
                "productName": "血栓通胶囊",
                "servicePeriod": {"start": "2026-04-11", "end": "2026-04-15"},
            },
            "sourcePatients": source_patients,
            "records": records,
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            payload_path = temp / "payload.json"
            workbook_path = temp / "不良反应清单.xlsx"
            preview_dir = temp / "previews"
            report_path = temp / "verification.json"
            payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            env = {**os.environ, "CODEX_NODE_MODULES": NODE_MODULES}

            build = subprocess.run(
                [
                    NODE,
                    str(BUILDER),
                    "--payload",
                    str(payload_path),
                    "--template",
                    str(TEMPLATE),
                    "--output",
                    str(workbook_path),
                    "--preview-dir",
                    str(preview_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(build.returncode, 0, build.stderr)
            self.assertTrue(workbook_path.is_file())
            rendered = load_workbook(workbook_path, read_only=True, data_only=True)
            sheet = rendered.worksheets[0]
            self.assertEqual(sheet["A1"].value, "不良反应（AE）记录清单")
            self.assertNotIn("草案", sheet["E3"].value)
            self.assertNotIn("草案", sheet["K3"].value or "")
            self.assertTrue(sheet["I3"].value)
            self.assertTrue(sheet["K3"].value)
            self.assertEqual(sheet["I4"].value, records[1]["treatmentOutcome"])
            self.assertEqual(sheet["K4"].value, records[1]["remark"])
            for row in (3, 4):
                self.assertNotIn(payload["meta"]["productName"], sheet[f"E{row}"].value)
                self.assertNotIn(payload["meta"]["productName"], sheet[f"G{row}"].value)
            headers = list(next(sheet.iter_rows(min_row=2, max_row=2, values_only=True)))
            self.assertEqual(len(headers), 11)
            self.assertNotIn("发现途径", headers)
            self.assertNotIn("关联随访记录", headers)
            self.assertEqual(sheet["F3"].value, "中度")
            self.assertEqual(sheet["F4"].value, "重度")
            rendered.close()
            self.assertEqual(
                {path.name for path in preview_dir.glob("*.png")},
                {"adverse-first.png", "adverse-middle.png", "adverse-last.png"},
            )

            verify = subprocess.run(
                [
                    NODE,
                    str(VERIFIER),
                    "--payload",
                    str(payload_path),
                    "--workbook",
                    str(workbook_path),
                    "--report",
                    str(report_path),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(verify.returncode, 0, verify.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["rowCount"], 2)
            self.assertEqual(report["distinctUseridCount"], 2)
            self.assertTrue(report["exactUseridOrderMatch"])
            self.assertTrue(report["occurrenceTimesFollowActivation"])
            self.assertTrue(report["occurrenceTimesWithinServicePeriod"])
            self.assertTrue(report["occurrenceTimesMatchActivationPeriodRule"])
            self.assertTrue(report["mildNarrativesExcludeManualVerificationWording"])
            self.assertTrue(report["medicationRelationshipsExcludePromotedProduct"])
            self.assertTrue(report["narrativesExcludePendingVerificationWording"])
            self.assertEqual(report["servicePeriod"], payload["meta"]["servicePeriod"])
            self.assertTrue(report["formulaErrors"].endswith("matched 0 entries"))

    def test_builder_rejects_mild_manual_wording_and_product_name_in_relationship(self):
        source_patient = patient("mild-user", "轻度患者", disease="脑梗死")
        base_record = {
            "userid": "mild-user",
            "disease": "脑梗死",
            "occurrenceTime": "2026-04-11 12:00:00",
            "discoveryMethod": "AI用药随访发现",
            "symptomDescription": "患者反馈出现短暂头晕，建议记录持续时间。",
            "severityGrade": "轻度",
            "medicationRelationship": "上述表现与用药时间可能存在先后关联，现有信息不足以确认因果关系。",
            "treatmentMeasures": "建议记录症状变化，必要时联系医师或药师评估。",
            "treatmentOutcome": "记录显示本次症状情况已完成评估。",
            "manualIntervention": "否",
            "followupRecord": "",
            "remark": "本次随访已完成记录。",
        }
        cases = [
            ({"symptomDescription": "患者反馈头晕，具体情况需人工核实。"}, "轻度患者"),
            ({"medicationRelationship": "上述表现与血栓通胶囊可能存在时间关联。"}, "推广产品"),
            ({"treatmentMeasures": "建议人工复核症状和当前用药。"}, "轻度患者"),
            ({"symptomDescription": "症状待核对。"}, "核验占位文案"),
            ({"medicationRelationship": "与用药的时间关系需核对。"}, "核验占位文案"),
            ({"treatmentMeasures": "需核对症状发生频次。"}, "核验占位文案"),
            ({"treatmentOutcome": "处理后转归待随访核实。"}, "核验占位文案"),
            ({"remark": "症状是否真实发生需核对。"}, "核验占位文案"),
            ({"treatmentOutcome": "观察是否出现头晕。"}, "不确定文案"),
            ({"treatmentOutcome": "后续随访记录症状变化。"}, "不确定文案"),
            ({"remark": "源表AE为“否”。"}, "不确定文案"),
            ({"remark": "非已证实事件。"}, "不确定文案"),
            ({"remark": 123}, "字符串字段"),
            ({"treatmentOutcome": None}, "字符串字段"),
        ]

        for mutation, expected_error in cases:
            with self.subTest(mutation=mutation):
                record = {**base_record, **mutation}
                payload = {
                    "meta": {
                        "sourcePatientCount": 1,
                        "targetPatientCount": 1,
                        "targetTags": ["轻度患者"],
                        "productName": "血栓通胶囊",
                        "servicePeriod": {"start": "2026-04-11", "end": "2026-04-15"},
                    },
                    "sourcePatients": [source_patient],
                    "records": [record],
                }
                with tempfile.TemporaryDirectory() as temp_dir:
                    temp = Path(temp_dir)
                    payload_path = temp / "payload.json"
                    payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                    build = subprocess.run(
                        [
                            NODE, str(BUILDER), "--payload", str(payload_path),
                            "--template", str(TEMPLATE), "--output", str(temp / "output.xlsx"),
                            "--preview-dir", str(temp / "previews"),
                        ],
                        env={**os.environ, "CODEX_NODE_MODULES": NODE_MODULES},
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(build.returncode, 0)
                    self.assertIn(expected_error, build.stderr)

    def test_verifier_rejects_product_name_in_relationship(self):
        source_patient = patient("mild-user", "轻度患者", disease="脑梗死")
        record = {
            "userid": "mild-user",
            "disease": "脑梗死",
            "occurrenceTime": "2026-04-11 12:00:00",
            "discoveryMethod": "AI用药随访发现",
            "symptomDescription": "患者反馈出现短暂头晕，建议记录持续时间。",
            "severityGrade": "轻度",
            "medicationRelationship": "上述表现与用药时间可能存在先后关联，现有信息不足以确认因果关系。",
            "treatmentMeasures": "建议记录症状变化，必要时联系医师或药师评估。",
            "treatmentOutcome": "记录显示本次症状情况已完成评估。",
            "manualIntervention": "否",
            "followupRecord": "",
            "remark": "本次随访已完成记录。",
        }
        payload = {
            "meta": {
                "sourcePatientCount": 1,
                "targetPatientCount": 1,
                "targetTags": ["轻度患者"],
                "productName": "血栓通胶囊",
                "servicePeriod": {"start": "2026-04-11", "end": "2026-04-15"},
            },
            "sourcePatients": [source_patient],
            "records": [record],
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            payload_path = temp / "payload.json"
            workbook_path = temp / "output.xlsx"
            report_path = temp / "verification.json"
            payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            env = {**os.environ, "CODEX_NODE_MODULES": NODE_MODULES}
            build = subprocess.run(
                [
                    NODE, str(BUILDER), "--payload", str(payload_path),
                    "--template", str(TEMPLATE), "--output", str(workbook_path),
                    "--preview-dir", str(temp / "previews"),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(build.returncode, 0, build.stderr)

            invalid_relationship = "上述表现与血栓通胶囊可能存在时间关联。"
            payload["records"][0]["medicationRelationship"] = invalid_relationship
            payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            workbook = load_workbook(workbook_path)
            workbook.worksheets[0]["G3"] = invalid_relationship
            workbook.save(workbook_path)
            workbook.close()

            verify = subprocess.run(
                [
                    NODE, str(VERIFIER), "--payload", str(payload_path),
                    "--workbook", str(workbook_path), "--report", str(report_path),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(verify.returncode, 0)
            self.assertIn("推广产品", verify.stderr)

            valid_relationship = "上述表现与用药时间可能存在先后关联，现有信息不足以确认因果关系。"
            payload["records"][0]["medicationRelationship"] = valid_relationship
            payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            workbook = load_workbook(workbook_path)
            workbook.worksheets[0]["G3"] = valid_relationship
            workbook.save(workbook_path)
            workbook.close()
            preview_dir = temp / "previews"

            for field, column in [
                ("symptomDescription", "E"),
                ("medicationRelationship", "G"),
                ("treatmentMeasures", "H"),
                ("treatmentOutcome", "I"),
                ("remark", "K"),
            ]:
                with self.subTest(pending_field=field):
                    pending_payload = copy.deepcopy(payload)
                    pending_payload["records"][0][field] = "相关内容待核对。"
                    pending_path = temp / f"pending-{field}.json"
                    pending_path.write_text(json.dumps(pending_payload, ensure_ascii=False), encoding="utf-8")
                    pending_book_path = temp / f"pending-{field}.xlsx"
                    pending_book = load_workbook(workbook_path)
                    pending_book.worksheets[0][f"{column}3"] = "相关内容待核对。"
                    pending_book.save(pending_book_path)
                    pending_book.close()
                    pending_report = temp / f"pending-{field}-report.json"
                    pending_verify = subprocess.run(
                        [NODE, str(VERIFIER), "--payload", str(pending_path),
                         "--workbook", str(pending_book_path), "--report", str(pending_report)],
                        env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(pending_verify.returncode, 0)
                    self.assertIn("核验占位文案", pending_verify.stderr)
                    self.assertFalse(pending_report.exists())

            for field, column, value in [
                ("treatmentOutcome", "I", "观察是否出现头晕。"),
                ("treatmentOutcome", "I", "后续随访记录症状变化。"),
                ("remark", "K", "源表AE为“否”。"),
                ("remark", "K", "非已证实事件。"),
            ]:
                with self.subTest(factual_field=field, value=value):
                    invalid_payload = copy.deepcopy(payload)
                    invalid_payload["records"][0][field] = value
                    invalid_path = temp / "invalid-facts.json"
                    invalid_path.write_text(json.dumps(invalid_payload, ensure_ascii=False), encoding="utf-8")
                    invalid_book_path = temp / "invalid-facts.xlsx"
                    invalid_book = load_workbook(workbook_path)
                    invalid_book.worksheets[0][f"{column}3"] = value
                    invalid_book.save(invalid_book_path)
                    invalid_book.close()
                    invalid_report = temp / "invalid-facts-report.json"
                    invalid_verify = subprocess.run(
                        [NODE, str(VERIFIER), "--payload", str(invalid_path),
                         "--workbook", str(invalid_book_path), "--report", str(invalid_report)],
                        env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(invalid_verify.returncode, 0)
                    self.assertIn("不确定文案", invalid_verify.stderr)
                    self.assertFalse(invalid_report.exists())

            contaminated = copy.deepcopy(payload)
            contaminated["records"][0]["symptomDescription"] += "涉及血栓通胶囊。"
            contaminated_payload = temp / "product-in-symptoms.json"
            contaminated_payload.write_text(json.dumps(contaminated, ensure_ascii=False), encoding="utf-8")
            rejected_output = temp / "product-in-symptoms-build.xlsx"
            rejected_build = subprocess.run(
                [NODE, str(BUILDER), "--payload", str(contaminated_payload),
                 "--template", str(TEMPLATE), "--output", str(rejected_output),
                 "--preview-dir", str(preview_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(rejected_build.returncode, 0)
            self.assertIn("症状描述不得包含当前产品名称", rejected_build.stderr)
            self.assertFalse(rejected_output.exists())

            contaminated_workbook = temp / "product-in-symptoms.xlsx"
            tampered = load_workbook(workbook_path)
            tampered.worksheets[0]["E3"] = contaminated["records"][0]["symptomDescription"]
            tampered.save(contaminated_workbook)
            tampered.close()
            rejected_report = temp / "product-in-symptoms-report.json"
            rejected_verify = subprocess.run(
                [NODE, str(VERIFIER), "--payload", str(contaminated_payload),
                 "--workbook", str(contaminated_workbook), "--report", str(rejected_report)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(rejected_verify.returncode, 0)
            self.assertIn("症状描述不得包含当前产品名称", rejected_verify.stderr)
            self.assertFalse(rejected_report.exists())

            invalid_cases = [
                ("before-activation", "2026-04-09 09:00:00", None, "未晚于激活时间"),
                ("equal-activation", "2026-04-10 10:00:00", None, "未晚于激活时间"),
                ("before-period", "2026-04-10 23:59:59", None, "服务周期"),
                ("after-period", "2026-04-16 00:00:00", None, "服务周期"),
                ("wrong-target-date", "2026-04-12 12:00:00", None, "目标日期"),
                ("before-afternoon-window", "2026-04-11 11:59:59", None, "目标下午时段"),
                ("after-afternoon-window", "2026-04-11 22:00:00", None, "目标下午时段"),
                ("invalid-time", "2026-04-31 09:00:00", None, "日期时间无效"),
                ("missing-period", None, {}, "服务周期"),
                ("invalid-period", None, {"start": "2026-04-11", "end": "2026-04-31"}, "服务周期"),
                ("reversed-period", None, {"start": "2026-04-16", "end": "2026-04-15"}, "服务周期"),
            ]
            for label, occurrence, period, error in invalid_cases:
                with self.subTest(case=label):
                    invalid_payload = copy.deepcopy(payload)
                    if occurrence is not None:
                        invalid_payload["records"][0]["occurrenceTime"] = occurrence
                    if period is not None:
                        invalid_payload["meta"]["servicePeriod"] = period
                    invalid_path = temp / f"{label}.json"
                    invalid_path.write_text(json.dumps(invalid_payload, ensure_ascii=False), encoding="utf-8")
                    rejected_output = temp / f"{label}-build.xlsx"
                    rejected_build = subprocess.run(
                        [NODE, str(BUILDER), "--payload", str(invalid_path),
                         "--template", str(TEMPLATE), "--output", str(rejected_output),
                         "--preview-dir", str(preview_dir)],
                        env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(rejected_build.returncode, 0)
                    self.assertIn(error, rejected_build.stderr)
                    self.assertFalse(rejected_output.exists())

                    tampered_path = temp / f"{label}-tampered.xlsx"
                    tampered = load_workbook(workbook_path)
                    if occurrence is not None:
                        tampered.worksheets[0]["D3"] = occurrence
                    tampered.save(tampered_path)
                    tampered.close()
                    rejected_report = temp / f"{label}-report.json"
                    rejected_verify = subprocess.run(
                        [NODE, str(VERIFIER), "--payload", str(invalid_path),
                         "--workbook", str(tampered_path), "--report", str(rejected_report)],
                        env=env, capture_output=True, text=True, check=False,
                    )
                    self.assertNotEqual(rejected_verify.returncode, 0)
                    self.assertIn(error, rejected_verify.stderr)
                    self.assertFalse(rejected_report.exists())

            tampered = load_workbook(workbook_path)
            tampered.worksheets[0]["D3"] = "2026-04-12 12:00:00"
            tampered_path = temp / "mismatched-time.xlsx"
            tampered.save(tampered_path)
            tampered.close()
            mismatch = subprocess.run(
                [NODE, str(VERIFIER), "--payload", str(payload_path),
                 "--workbook", str(tampered_path), "--report", str(temp / "mismatch-report.json")],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(mismatch.returncode, 0)
            self.assertIn("发生时间与payload不一致", mismatch.stderr)


if __name__ == "__main__":
    unittest.main()
