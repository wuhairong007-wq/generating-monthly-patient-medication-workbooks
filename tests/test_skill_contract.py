import unittest
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile


SKILL_DIR = Path(__file__).resolve().parents[1]


class SkillContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        cls.contract = (SKILL_DIR / "references" / "input-output-contract.md").read_text(encoding="utf-8")
        cls.clinical_rules = (SKILL_DIR / "references" / "clinical-generation-rules.md").read_text(encoding="utf-8")
        cls.rules = (SKILL_DIR / "references" / "adverse-reaction-generation-rules.md").read_text(encoding="utf-8")
        cls.interview_workflow = (SKILL_DIR / "references" / "patient-interview-workflow.md").read_text(encoding="utf-8")
        cls.interview_contract = (SKILL_DIR / "references" / "deep-interview-template-contract.md").read_text(encoding="utf-8")
        cls.agent = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")

    def test_description_triggers_adverse_reaction_workflow(self):
        frontmatter = self.skill.split("---", 2)[1]
        self.assertIn("生成不良反应清单", frontmatter)

    def test_skill_declares_semantic_version(self):
        frontmatter = self.skill.split("---", 2)[1]
        self.assertIn('version: "1.25.2"', frontmatter)

    def test_similar_diagnoses_can_route_as_audited_demo_scenarios(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            self.assertIn("相近诊断", document)
            self.assertIn("medicationScenario.assumptions", document)
            self.assertIn("不得伪装成直接疾病依据", document)
            self.assertTrue("安全冲突" in document or "已知安全限制" in document
                            or "过敏、禁忌" in document)
        self.assertIn("不得用情景覆盖", self.clinical_rules)

    def test_demo_research_belongs_to_assistant(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            self.assertIn("系统演示", document)
            self.assertIn("researchTasks", document)
            self.assertIn("mg/kg", document)

    def test_summary_plan_omits_conditional_notes_without_changing_dosing(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            for phrase in ("（疼痛时）", "（恶心时）", "singleDose", "启用条件",
                           "商品名括号", "剂量换算括号"):
                self.assertIn(phrase, document)

    def test_missing_medication_context_uses_audited_scenarios(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            for field in ("allowMedicationSimulation", "medicationScenario", "assumptions",
                          "rationale", "medicationSimulationAudit"):
                self.assertIn(field, document)

    def test_medication_scenario_routing_is_shared_before_product_specific_steps(self):
        shared_rules = self.skill.split("## 执行流程", 1)[0]
        for field in ("allowMedicationSimulation", "medicationScenario", "medicationSimulationAudit"):
            self.assertIn(field, shared_rules)
        for document in (self.skill, self.contract, self.clinical_rules):
            self.assertIn("产品类型=用药", document)
            self.assertIn("产品类型=器械", document)
            self.assertIn("源表 `用药方案`、`用药周期` 为空", document)

    def test_device_medications_target_post_discharge_recovery(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            for phrase in ("出院后康复用药", "careStage", "postDischarge", "dischargeRationale"):
                self.assertIn(phrase, document)
            self.assertNotIn("疾病相关或围手术期药品", document)
            self.assertNotIn("疾病相关/围手术期药品", document)

    def test_medication_precautions_and_clock_time_contract(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            for phrase in ("饮食禁忌", "合并用药", "用药观察", "储存保存", "HH:mm",
                           "06:00、14:00、22:00", "06:00、22:00"):
                self.assertIn(phrase, document)
        self.assertIn("缺项", self.contract)
        self.assertIn("不猜测", self.contract)

    def test_precautions_document_punctuation_normalization_and_validation(self):
        for document in (self.skill, self.contract, self.clinical_rules):
            for phrase in ("连续标点", "。；", "追加说明", "小数", "最终验证器"):
                self.assertIn(phrase, document)

    def test_documents_manufacturer_medication_column_fallback(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("关联厂家用药", document)
            self.assertIn("缺少", document)
            self.assertIn("联合用药", document)
            self.assertIn("不是临床证据", document)
            self.assertIn("跳过该字段的生成", document)
            self.assertIn("sourceCombinedMedication", document)
            self.assertIn("空值保持为空", document)
            self.assertIn("用药方案、处方和逐药明细必须与源列一致", document)
            self.assertIn("不代表完整治疗方案", document)
            self.assertNotIn("不要求 M 列等于内部生成药名列表", document)
        for document in [self.skill, self.contract]:
            self.assertIn("medicationReminder17", document)
            self.assertIn("手术方案", document)

    def test_insight_metrics_keep_all_combination_modes(self):
        schema = (SKILL_DIR / "references" / "insight-report-schema.md").read_text(encoding="utf-8")
        base_metrics = (SKILL_DIR / "scripts" / "extract_insight_sources.py").read_text(encoding="utf-8")
        monthly_metrics = (SKILL_DIR / "scripts" / "monthly_insight_metrics.py").read_text(encoding="utf-8")
        self.assertIn("combinationModeDistribution`按登记记录计数并保留全部组合", schema)
        self.assertNotIn("most_common(12)", base_metrics)
        self.assertNotIn("most_common(12)", monthly_metrics)

    def test_documents_source_metadata_input_and_output_columns(self):
        for document in [self.skill, self.contract]:
            for expected in ["用户类型", "来源任务ID", "来源月份", "medicationReminder16", "medicationReminder18"]:
                self.assertIn(expected, document)
            self.assertIn("用药提醒固定输出 18 列", document)
            self.assertIn("用药方案固定输出 13 列", document)
            self.assertIn("空值保持为空", document)

    def test_interview_records_title_and_overview_exclude_product_name(self):
        for document in [self.skill, self.interview_workflow, self.interview_contract]:
            self.assertIn("主标题固定为“患者访谈记录明细”", document)
            self.assertIn("调研对象概述", document)
            self.assertIn("不得包含产品名称", document)
            self.assertIn("本次调研访谈14位发生中度不良反应的患者", document)
        self.assertIn("<产品>_患者访谈记录明细_<YYYY-MM>", self.interview_workflow)
        self.assertIn("<产品>_患者访谈记录明细_<YYYY-MM>", self.interview_contract)

        template = SKILL_DIR / "assets" / "patient-interview-records-template.docx"
        with ZipFile(template) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        paragraphs = [
            "".join(node.text or "" for node in paragraph.findall(".//w:t", namespace)).strip()
            for paragraph in root.findall(".//w:body/w:p", namespace)
        ]
        paragraphs = [text for text in paragraphs if text]
        self.assertEqual(paragraphs[0], "患者访谈记录明细")
        overview_index = paragraphs.index("一、调研对象概述")
        overview = paragraphs[overview_index + 1]
        self.assertNotIn("腔内连发施夹器", overview)
        self.assertNotIn("均使用了", overview)

    def test_deep_interview_overview_tables_start_with_sequence_and_name(self):
        for document in [self.skill, self.interview_workflow, self.interview_contract]:
            self.assertIn("首列", document)
            self.assertIn("“序号”", document)
            self.assertIn("第二列", document)
            self.assertIn("“姓名”", document)
            self.assertIn("selectedPatients", document)
            self.assertIn("从 1 连续", document)

        for template_name, expected_columns in [
            ("patient-interview-analysis-template.docx", 5),
            ("patient-interview-records-template.docx", 8),
        ]:
            template = SKILL_DIR / "assets" / template_name
            with ZipFile(template) as archive:
                root = ElementTree.fromstring(archive.read("word/document.xml"))
            namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            table = root.find(".//w:tbl", namespace)
            rows = table.findall("./w:tr", namespace)
            headers = [
                "".join(node.text or "" for node in cell.findall(".//w:t", namespace)).strip()
                for cell in rows[0].findall("./w:tc", namespace)
            ]
            self.assertEqual(len(headers), expected_columns)
            self.assertEqual(headers[:2], ["序号", "姓名"])
            sequences = [
                "".join(node.text or "" for node in row.findall("./w:tc", namespace)[0].findall(".//w:t", namespace)).strip()
                for row in rows[1:]
            ]
            self.assertEqual(sequences, [str(index) for index in range(1, len(rows))])

        records_template = SKILL_DIR / "assets" / "patient-interview-records-template.docx"
        with ZipFile(records_template) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        tables = root.findall(".//w:tbl", namespace)
        self.assertGreater(len(tables), 1)
        for table in tables[1:]:
            grid_columns = table.findall("./w:tblGrid/w:gridCol", namespace)
            self.assertEqual(len(grid_columns), 2)
            content_rows = table.findall("./w:tr", namespace)[1:]
            self.assertTrue(content_rows)
            for row in content_rows:
                self.assertEqual(len(row.findall("./w:tc", namespace)), 2)

    def test_documents_special_company_consumable_rules(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("公司：", document)
            self.assertIn("companyName", document)
            self.assertIn("商联医药(河南)有限公司（器械）", document)
            self.assertIn("耗材名称", document)
            self.assertIn("处方清单不能包含当前产品名称", document)

    def test_documents_normal_patient_tag_compatibility(self):
        for document in [self.skill, self.contract]:
            self.assertIn("患者标签", document)
            self.assertIn("正常", document)
            self.assertIn("兼容旧值", document)

    def test_adverse_reactions_require_service_period_and_follow_activation(self):
        for document in [self.skill, self.contract, self.rules]:
            self.assertIn("服务周期", document)
            self.assertIn("严格晚于", document)
            self.assertIn("--service-start", document)
            self.assertIn("--service-end", document)
            self.assertIn("07:30:00", document)
            self.assertIn("12:00:00", document)
            self.assertIn("加1天", document)
            self.assertIn("加2天", document)
            self.assertIn("11:59:59", document)
            self.assertIn("21:59:59", document)
            self.assertIn("occurrenceTimesMatchActivationPeriodRule", document)
            self.assertIn("停止生成", document)
            self.assertNotIn("早于激活时间", document)
            self.assertNotIn("小于激活时间", document)
        self.assertIn("服务周期：", self.agent)

    def test_documents_patient_level_allergy_screening_for_every_output_drug(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("当前产品", document)
            self.assertIn("直接产品辅助品", document)
            self.assertIn("最终输出前", document)
            self.assertIn("停止生成", document)

    def test_documents_automatic_zero_candidate_search_safety(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("AUTO_MEDICATION_SEARCH=0", document)
            self.assertIn("searchAudit", document)
            self.assertIn("搜索摘要", document)
            self.assertIn("白名单", document)
            self.assertIn("字段不完整", document)

    def test_documents_supported_patient_input_formats(self):
        for document in [self.skill, self.contract]:
            self.assertIn("monthlyPatient18", document)
            self.assertIn("medicationReminder13", document)
            self.assertIn("medicationReminder14", document)
            self.assertIn("medicationReminder15", document)
            self.assertIn("sourceConfirmationTime", document)
            self.assertIn(
                "不从旧 `手术名称`、`耗材名称`、`联合用药` 或 `用药方案` 文本反推临床事实",
                self.skill,
            )
            self.assertIn(
                "不得读取或解析旧 `手术名称`、`耗材名称`、`联合用药`、`用药方案`",
                self.contract,
            )

    def test_documents_patient_count_scaled_plan_diversity(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("ceil(患者数/100)", document)
            self.assertIn("数量越大", document)
            self.assertIn("确定性轮换", document)
            self.assertIn("候选组合不足", document)
            self.assertIn("regimenVariants", document)
            self.assertIn("停止生成", document)
            self.assertIn("不得用无关药品凑数", document)

    def test_documents_concise_medication_plan_field(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("展示名称+每次用量", document)
            self.assertIn("有几种就显示几种", document)
            self.assertIn("displayName", document)
            self.assertIn("drugName", document)
            self.assertIn("不得自行猜测商品名", document)
            self.assertIn("用药方案字段不得包含“用药草案：”", document)
            self.assertIn("prescriptionList", document)

    def test_monthly_medication_rules_document_evidenced_plan_minimums(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("minimumCombinedMedicationCount", document)
            self.assertIn("minimumDiseaseMedicationCount", document)
            self.assertIn("medicationCountRationale", document)
            self.assertIn("默认", document)
            self.assertIn("直接产品辅助品不计入", document)
            self.assertIn("不得用无关药品凑数", document)
        self.assertIn("念珠菌性阴道炎", self.skill)
        self.assertIn("单药或双药", self.clinical_rules)

    def test_skill_documents_failure_instead_of_unrelated_medication_filling(self):
        for expected in ["停止生成", "不得用无关药品凑数", "过敏", "疾病依据"]:
            self.assertIn(expected, self.skill)

    def test_disease_candidates_require_structured_linkage_evidence(self):
        for document in [self.skill, self.contract, self.clinical_rules]:
            self.assertIn("diseaseTreatment", document)
            self.assertIn("疾病关联理由", document)
            self.assertIn("药品依据", document)

    def test_adverse_reaction_trigger_requires_product(self):
        self.assertIn("产品：", self.skill)
        self.assertIn("产品：", self.contract)
        self.assertIn("产品：", self.agent)
        self.assertNotIn("不要求产品类型或产品名称", self.skill)
        self.assertNotIn("不要求产品类型或产品名称", self.contract)

    def test_rules_do_not_force_draft_prefixes(self):
        self.assertNotIn("备注必须标注“人工审核草案”", self.rules)
        self.assertIn("不得添加固定", self.rules)

    def test_skill_references_all_adverse_reaction_resources(self):
        for expected in [
            "references/adverse-reaction-generation-rules.md",
            "scripts/generate_adverse_reactions.py",
            "scripts/build_adverse_reaction_workbook.mjs",
            "scripts/verify_adverse_reaction_workbook.mjs",
            "assets/adverse-reaction-template.xlsx",
        ]:
            self.assertIn(expected, self.skill)

    def test_contract_contains_required_fields_and_filtered_coverage_rule(self):
        for field in [
            "userid",
            "symptomDescription",
            "severityGrade",
            "treatmentMeasures",
            "treatmentOutcome",
            "remark",
        ]:
            self.assertIn(field, self.contract)
        self.assertIn("只输出", self.contract)
        self.assertIn("轻度患者", self.contract)
        self.assertIn("中度患者", self.contract)
        self.assertIn("重度患者", self.contract)

    def test_adverse_reaction_rules_require_age_disease_and_diversity(self):
        for expected in ["实际年龄", "年龄段", "主要症状", "伴随表现", "userid"]:
            self.assertIn(expected, self.rules)
        self.assertIn("重复率", self.rules)
        self.assertIn("实际年龄", self.skill)
        self.assertIn("重复率", self.skill)

    def test_adverse_reaction_symptoms_exclude_current_product_information(self):
        for document in [self.skill, self.contract, self.rules]:
            self.assertIn("症状描述不得包含当前产品信息", document)
            self.assertNotIn("症状描述和关系分析必须包含当前产品名称", document)
            self.assertNotIn("症状描述必须包含产品名称", document)

    def test_adverse_reaction_wording_excludes_manual_review_for_mild_and_product_from_relationship(self):
        for document in [self.skill, self.contract, self.rules]:
            self.assertIn("轻度患者", document)
            self.assertIn("人工核验措辞", document)
            self.assertIn("关系分析不得包含当前推广产品", document)
            self.assertIn("商品名", document)
            self.assertIn("已知别名", document)

    def test_agent_metadata_mentions_adverse_reaction_workbook(self):
        self.assertIn("不良反应", self.agent)


if __name__ == "__main__":
    unittest.main()
