#!/usr/bin/env python3
import argparse
import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, time, timedelta
from pathlib import Path

from search_disease_medications import is_allowed_url, search_candidates
from medication_fields import (
    SPECIAL_DEVICE_COMPANY, append_precaution_note, effective_combined_medication_source,
    format_precautions, medication_plan_dose,
    normalize_medication_time, precaution_sections,
)


REQUIRED_MEDICATION_FIELDS = [
    "drugName", "specification", "singleDose", "route", "frequency",
    "medicationTime", "treatmentDays", "precautions",
]
REGIMEN_FIELDS = ("specification", "singleDose", "route", "frequency", "medicationTime", "treatmentDays")
ROUTE_WORDS = re.compile(r"口服|肌肉注射|肌内注射|静脉滴注|静脉注射|皮下注射")
DOSAGE_FORM_SUFFIX = re.compile(
    r"(?:肠溶|缓释|控释|分散|咀嚼|阴道|泡腾|口崩|滴丸)?"
    r"(?:片|胶囊|颗粒|注射液|口服液|滴眼液|滴剂|软膏|乳膏|凝胶|栓剂?|喷雾剂|粉针剂|粉|散|丸|液)$"
)
MIN_COMBINED_MEDICATION_COUNT = 3
MIN_DISEASE_MEDICATION_COUNT = 2
UNCERTAIN_SURGERY = re.compile(r"待确认|待核实|待核对|待明确|待定|未详|不详|未明确|不明确|未确定|不确定|未核实|尚未核实|适用性不明|需确认|需核实|需明确|可能|疑似|暂不确定|无法确定")


def device_medication_minimum(profile):
    if profile.get("simulation") is True and profile.get("allowSimulation") is not False:
        return 1
    return 3


def disease_plan_minimums(plan, profile):
    plan_id = str(plan.get("id", "")).strip() or "未命名疾病方案"
    device = profile.get("productType") == "器械"
    combined_default = device_medication_minimum(profile) if device else MIN_COMBINED_MEDICATION_COUNT
    disease_default = combined_default if device else MIN_DISEASE_MEDICATION_COUNT
    combined = plan.get("minimumCombinedMedicationCount", combined_default)
    disease = plan.get("minimumDiseaseMedicationCount", disease_default)
    if not isinstance(combined, int) or not 1 <= combined <= 5:
        raise ValueError(f"{plan_id}的minimumCombinedMedicationCount必须为1至5的整数")
    if not isinstance(disease, int) or not 0 <= disease <= (5 if device else 4):
        raise ValueError(f"{plan_id}的minimumDiseaseMedicationCount超出合法整数范围")
    if device:
        if type(combined) is not int or type(disease) is not int or combined < combined_default or disease < disease_default:
            raise ValueError(f"{plan_id}器械联合用药及疾病治疗药均至少{disease_default}种，且数量须为整数，器械不计入药品数")
        if combined < disease:
            raise ValueError(f"{plan_id}器械总用药最低数量不能小于疾病治疗药数量")
        return combined, disease
    if combined < 1 + disease:
        raise ValueError(f"{plan_id}的总用药最低数量不能小于当前产品加疾病治疗药数量")
    if combined < MIN_COMBINED_MEDICATION_COUNT or disease < MIN_DISEASE_MEDICATION_COUNT:
        if not str(plan.get("medicationCountRationale", "")).strip():
            raise ValueError(f"{plan_id}降低用药最低数量时必须提供medicationCountRationale")
    return combined, disease


def minimum_unique_medication_plan_count(patient_count):
    if patient_count <= 0:
        return 0
    return math.ceil(patient_count / 100)


def load_json(path):
    return json.loads(Path(path).expanduser().resolve().read_text(encoding="utf-8"))


def confirmation_time(userid, activated_at):
    latest = datetime.combine(activated_at.date(), time(21, 59, 59))
    candidate = activated_at + timedelta(minutes=30)
    if candidate <= latest:
        return candidate.replace(microsecond=0)
    if activated_at < latest:
        available = max(int((latest - activated_at).total_seconds()), 1)
        digest = int(hashlib.sha256(userid.encode()).hexdigest()[:8], 16)
        return (activated_at + timedelta(seconds=1 + digest % available)).replace(microsecond=0)
    next_day = activated_at.date() + timedelta(days=1)
    if next_day.month == activated_at.month:
        digest = int(hashlib.sha256(userid.encode()).hexdigest()[:8], 16)
        return datetime.combine(next_day, time(6 + digest % 4, digest % 60, digest // 60 % 60))
    raise ValueError(f"{userid}在激活当月不存在合法确认时间")


def text_contains_any(text, values):
    return any(str(value) in text for value in values)


def matches(patient, conditions):
    checks = []
    if "diseaseEqualsAny" in conditions:
        checks.append(patient["disease"] in conditions["diseaseEqualsAny"])
    if "diseaseContainsAny" in conditions:
        checks.append(text_contains_any(patient["disease"], conditions["diseaseContainsAny"]))
    if "genderAny" in conditions:
        checks.append(patient["gender"] in conditions["genderAny"])
    if "ageMin" in conditions:
        checks.append(patient["age"] >= int(conditions["ageMin"]))
    if "ageMax" in conditions:
        checks.append(patient["age"] <= int(conditions["ageMax"]))
    if "allergyContainsAny" in conditions:
        checks.append(text_contains_any(patient["allergyHistory"], conditions["allergyContainsAny"]))
    if "allergyNotContainsAny" in conditions:
        checks.append(not text_contains_any(patient["allergyHistory"], conditions["allergyNotContainsAny"]))
    if "aeEqualsAny" in conditions:
        checks.append(patient["adverseEvent"] in conditions["aeEqualsAny"])
    return all(checks) if checks else True


def missing_fields(item, fields):
    return [field for field in fields if item.get(field) is None or not str(item[field]).strip()]


def validated_medication(raw, patient):
    medication = dict(raw)
    observation_notes = []
    for rule in medication.pop("ageDoseRules", []):
        if matches(patient, {key: rule[key] for key in ("ageMin", "ageMax") if key in rule}):
            if "singleDose" in rule:
                medication["singleDose"] = rule["singleDose"]
            if "precautions" in rule:
                observation_notes.append(rule["precautions"])
            break
    sex_note = medication.pop("femalePrecautions", "") if patient["gender"] == "女" else medication.pop("malePrecautions", "")
    medication.pop("femalePrecautions", None)
    medication.pop("malePrecautions", None)
    medication.pop("avoidIfAllergyContains", None)
    medication.pop("role", None)
    medication.pop("rationale", None)
    medication.pop("diseaseRationale", None)
    medication.pop("evidence", None)
    missing = missing_fields(medication, REQUIRED_MEDICATION_FIELDS)
    if missing:
        raise ValueError(f'{patient["userid"]}药品{medication.get("drugName", "")}缺少{"、".join(missing)}')
    if "displayName" in medication:
        if not isinstance(medication["displayName"], str) or not medication["displayName"].strip():
            raise ValueError(
                f'{patient["userid"]}药品{medication.get("drugName", "")}的displayName必须为非空字符串'
            )
        medication["displayName"] = medication["displayName"].strip()
    else:
        medication["displayName"] = str(medication["drugName"]).strip()
    if not re.fullmatch(r"每日\d+次", str(medication["frequency"])):
        raise ValueError(f'{medication["drugName"]}频次必须为每日N次')
    if ROUTE_WORDS.search(str(medication["medicationTime"])):
        raise ValueError(f'{medication["drugName"]}用药时间混入给药途径')
    if type(medication["treatmentDays"]) is not int or medication["treatmentDays"] <= 0:
        raise ValueError(f'{medication["drugName"]}疗程天数必须为正整数')
    context = f'{patient["userid"]}药品{medication["drugName"]}'
    sections = precaution_sections(medication["precautions"], context)
    medication["medicationTime"], time_note = normalize_medication_time(medication["medicationTime"], context)
    if time_note:
        section = "饮食禁忌" if re.search(r"餐|饭|空腹|进食|饮食", time_note) else "用药观察"
        sections[section] += f"；{time_note}"
    if sex_note:
        observation_notes.append(str(sex_note).strip("；"))
    if patient["allergyHistory"] != "无":
        observation_notes.append(f'既往过敏史：{patient["allergyHistory"]}，用药前再次核对')
    if patient["adverseEvent"] not in {"否", "无", "未发生"}:
        observation_notes.append(f'本月AE记录为{patient["adverseEvent"]}，继续用药前先评估')
    if observation_notes:
        sections["用药观察"] += "；" + "；".join(observation_notes)
    medication["precautions"] = format_precautions(precaution_sections(sections, context))
    return medication


def regimen_variant_count(raw_medication):
    variants = raw_medication.get("regimenVariants", [])
    if variants is None:
        return 1
    if not isinstance(variants, list):
        raise ValueError(f'{raw_medication.get("drugName", "")}的regimenVariants必须为数组')
    return len(variants) or 1


def validate_discharge_medication(medication, context):
    label = f'{context}药品{medication.get("drugName", "")}出院后康复用药'
    if medication.get("careStage") != "postDischarge":
        raise ValueError(f"{label}必须明确careStage=postDischarge，不得使用仅住院或术中用药")
    rationale = medication.get("dischargeRationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError(f"{label}缺少非空dischargeRationale")
    evidence = medication.get("evidence")
    if not isinstance(evidence, list) or not evidence or not all(
        isinstance(item, dict)
        and all(isinstance(item.get(field), str) and item[field].strip()
                for field in ("title", "url", "scope"))
        for item in evidence
    ):
        raise ValueError(f"{label}必须提供包含title、url、scope的药品依据")


def apply_regimen_variant(raw_medication, variant_index, product_type="用药", context=""):
    medication = dict(raw_medication)
    variants = medication.pop("regimenVariants", []) or []
    if not variants:
        return medication

    variant = variants[variant_index % len(variants)]
    if not isinstance(variant, dict):
        raise ValueError(f'{medication.get("drugName", "")}的regimenVariants元素必须为对象')
    if product_type == "器械":
        # A changed regimen needs its own discharge evidence, not inherited metadata.
        validate_discharge_medication({"drugName": medication.get("drugName"), **variant}, context)
    if not variant.get("evidence"):
        raise ValueError(f'{medication.get("drugName", "")}的regimenVariants必须提供药品依据')
    invalid_fields = set(variant) - {
        "displayName", "specification", "singleDose", "route", "frequency",
        "medicationTime", "treatmentDays", "precautions", "evidence",
        "careStage", "dischargeRationale",
    }
    if invalid_fields:
        raise ValueError(
            f'{medication.get("drugName", "")}的regimenVariants包含不允许字段：'
            f'{"、".join(sorted(invalid_fields))}'
        )
    medication.update(variant)
    for field in REQUIRED_MEDICATION_FIELDS:
        if medication.get(field) in (None, ""):
            raise ValueError(f'{medication.get("drugName", "")}的regimenVariants覆盖后缺少{field}')
    return medication


def safe_for_allergy(medication, allergy):
    return allergy_conflict_keyword(medication, allergy) is None


def allergy_conflict_keyword(medication, allergy):
    if allergy == "无":
        return None
    normalized_allergy = re.sub(r"[\s,，、；;:：()（）\[\]【】]", "", str(allergy))
    drug_name = str(medication.get("drugName", "")).strip()
    normalized_drug_name = re.sub(r"[\s,，、；;:：()（）\[\]【】]", "", drug_name)
    keywords = [str(value).strip() for value in medication.get("avoidIfAllergyContains", [])]
    if normalized_drug_name:
        keywords.append(normalized_drug_name)
        generic_name = DOSAGE_FORM_SUFFIX.sub("", normalized_drug_name)
        if len(generic_name) >= 2:
            keywords.append(generic_name)
    for keyword in keywords:
        normalized_keyword = re.sub(r"[\s,，、；;:：()（）\[\]【】]", "", keyword)
        if normalized_keyword and normalized_keyword in normalized_allergy:
            return keyword
    return None


def ensure_medications_safe_for_allergy(medications, patient):
    for medication in medications:
        keyword = allergy_conflict_keyword(medication, patient["allergyHistory"])
        if keyword:
            raise ValueError(
                f'{patient["userid"]}既往过敏史{patient["allergyHistory"]}与药品'
                f'{medication.get("drugName", "")}冲突（匹配：{keyword}），停止生成；'
                "请补充安全替代方案或人工审核"
            )


def prescription_entry(medication):
    return (
        f'{medication["drugName"]} 规格{medication["specification"]}，每次{medication["singleDose"]}，'
        f'{medication["route"]}，{medication["frequency"]}，{medication["medicationTime"]}，'
        f'疗程{medication["treatmentDays"]}天；{medication["precautions"]}；须经医师或药师审核'
    )


def clean_surgery_name(name):
    """Keep simulation labels at file level, preserving clinical qualifiers."""
    name = re.sub(r"[（(]\s*模拟候选\s*[）)]", "", name)
    name = re.sub(r"([（(])\s*模拟候选\s*[；;、]\s*", r"\1", name)
    return name.replace("模拟候选", "").strip()


def resolve_surgery(profile, patient):
    if profile["productType"] == "用药":
        return "", None
    matched = []
    context = f'{patient["userid"]}（产品：{profile["productName"]}；疾病：{patient["disease"]}）'
    for rule in profile.get("surgeryRules", []):
        conditions = rule.get("when", {})
        if not (conditions.get("diseaseEqualsAny") or conditions.get("diseaseContainsAny")):
            raise ValueError("器械手术规则必须包含明确的疾病条件")
        name = rule.get("surgeryName")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("器械手术规则的surgeryName不能为空")
        name = clean_surgery_name(name)
        if not name:
            raise ValueError("器械手术规则的surgeryName不能仅包含模拟标识")
        if matches(patient, conditions):
            matched.append(name.strip())
    if len(matched) > 1:
        raise ValueError(f'{context}匹配到多个手术方案，需明确唯一适用术式')
    if matched and not UNCERTAIN_SURGERY.search(matched[0]):
        return matched[0], None
    reason = f'手术名称含不确定表述：{matched[0]}' if matched else '没有匹配到规范手术方案'
    if profile.get("allowSimulation", True):
        fallback = []
        for rule in profile.get("simulatedSurgeryRules", []):
            conditions = rule.get("when", {})
            if not (conditions.get("diseaseEqualsAny") or conditions.get("diseaseContainsAny")):
                raise ValueError("补全手术规则必须包含明确的疾病条件")
            if matches(patient, conditions):
                fallback.append(rule)
        if len(fallback) > 1:
            raise ValueError(f'{context}匹配到多个补全术式，需明确唯一规则')
        if fallback:
            rule = fallback[0]
            name = rule.get("surgeryName")
            if not isinstance(name, str) or not name.strip() or UNCERTAIN_SURGERY.search(name) or "模拟" in name:
                raise ValueError(f'{context}补全手术名称必须为非空规范术式')
            assumptions = rule.get("assumptions")
            rationale = rule.get("rationale")
            if not isinstance(assumptions, list) or not assumptions or not all(isinstance(x, str) and x.strip() for x in assumptions):
                raise ValueError(f'{context}补全术式必须记录内部assumptions')
            if not isinstance(rationale, str) or not rationale.strip():
                raise ValueError(f'{context}补全术式必须记录内部rationale')
            return name.strip(), {"userid": patient["userid"], "productName": profile["productName"],
                                  "disease": patient["disease"], "surgeryName": name.strip(),
                                  "reason": reason, "assumptions": assumptions, "rationale": rationale}
    raise ValueError(f'{context}{reason}；需补充疾病专属AI情景规则，真实模式需补充依据')


def choose_surgery(profile, patient):
    return resolve_surgery(profile, patient)[0]


def validate_profile(profile):
    if profile.get("schemaVersion") != 2:
        raise ValueError("product profile schemaVersion必须为2")
    if not str(profile.get("companyName", "")).strip():
        raise ValueError("公司名称为空")
    if "baseCompanions" in profile or "conditionalGroups" in profile:
        raise ValueError("schema v2不得使用baseCompanions或顶层conditionalGroups")

    for adjunct in profile.get("directProductAdjuncts", []):
        if adjunct.get("role") != "directProductAdjunct" or not str(adjunct.get("rationale", "")).strip():
            raise ValueError("直接产品辅助品必须声明role和rationale")

    plans = profile.get("diseasePlans")
    if not isinstance(plans, list) or not plans:
        raise ValueError("product profile必须包含非空diseasePlans")

    plan_ids = []
    for plan in plans:
        if "_resolvedMedication" in plan:
            raise ValueError("疾病方案不允许预置内部字段_resolvedMedication")
        plan_id = str(plan.get("id", "")).strip()
        if not plan_id:
            raise ValueError("疾病方案id不能为空")
        plan_ids.append(plan_id)
        when = plan.get("when", {})
        if not (when.get("diseaseEqualsAny") or when.get("diseaseContainsAny")):
            raise ValueError(f"{plan_id}的diseasePlan.when必须包含疾病条件")
        if not plan.get("evidence"):
            raise ValueError(f"{plan_id}疾病方案缺少权威依据")
        if not isinstance(plan.get("allowProductOnly"), bool):
            raise ValueError(f"{plan_id}必须显式设置allowProductOnly")
        disease_plan_minimums(plan, profile)
        if not isinstance(plan.get("medicationGroups", []), list):
            raise ValueError(f"{plan_id}的medicationGroups必须为数组")
        for group in plan.get("medicationGroups", []):
            for medication in group.get("alternatives", []):
                drug_name = str(medication.get("drugName", "")).strip()
                if (
                    medication.get("role") != "diseaseTreatment"
                    or not str(medication.get("diseaseRationale", "")).strip()
                    or not medication.get("evidence")
                ):
                    raise ValueError(f"{plan_id}中的{drug_name}必须声明diseaseTreatment角色、疾病关联理由和药品依据")
    if len(plan_ids) != len(set(plan_ids)):
        raise ValueError("疾病方案id不得重复")


def choose_disease_plan(profile, patient):
    matched = [plan for plan in profile["diseasePlans"] if matches(patient, plan["when"])]
    if not matched:
        raise ValueError(f'{patient["userid"]}的疾病{patient["disease"]}没有匹配的diseasePlan')
    if len(matched) > 1:
        plan_ids = "、".join(str(plan["id"]) for plan in matched)
        raise ValueError(f'{patient["userid"]}的疾病{patient["disease"]}同时匹配多个diseasePlan：{plan_ids}')
    return matched[0]


def medication_scenario_audit(profile, disease_plan, patient, drug_names):
    scenario = disease_plan.get("medicationScenario")
    if scenario is None:
        return None
    context = f'{patient["userid"]}疾病方案{disease_plan["id"]}用药情景'
    if profile.get("allowMedicationSimulation") is not True or profile.get("allowSimulation") is False:
        raise ValueError(f"{context}未启用情景补全或处于真实模式")
    if not isinstance(scenario, dict):
        raise ValueError(f"{context}必须为对象")
    assumptions = scenario.get("assumptions")
    rationale = scenario.get("rationale")
    if not isinstance(assumptions, list) or not assumptions or not all(
        isinstance(value, str) and value.strip() for value in assumptions
    ):
        raise ValueError(f"{context}必须记录非空assumptions")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError(f"{context}必须记录非空rationale")
    return {
        "userid": patient["userid"], "disease": patient["disease"],
        "planId": disease_plan["id"], "drugNames": drug_names,
        "assumptions": assumptions, "rationale": rationale,
    }


def safe_group_alternatives(disease_plan, patient):
    selected_groups = []
    for group in disease_plan.get("medicationGroups", []):
        if not matches(patient, group.get("when", {})):
            continue
        alternatives = [
            item for item in group.get("alternatives", [])
            if safe_for_allergy(item, patient["allergyHistory"])
        ]
        if not alternatives:
            if group.get("required", False):
                raise ValueError(f'{patient["userid"]}条件组{group.get("id", "")}无安全替代药')
            continue
        selected_groups.append((group, alternatives))
    return selected_groups


def choose_medication_combination(selected_groups, combination_index):
    medications = []
    remaining_index = combination_index
    for _, alternatives in selected_groups:
        medications.append(alternatives[remaining_index % len(alternatives)])
        remaining_index //= len(alternatives)
    return medications


def medication_combination_count(selected_groups):
    count = 1
    for _, alternatives in selected_groups:
        count *= len(alternatives)
    return count


def apply_regimen_variants(raw_medications, variant_index, product_type="用药", context=""):
    medications = []
    remaining_index = variant_index
    for raw_medication in raw_medications:
        if product_type == "器械":
            validate_discharge_medication(raw_medication, context)
        medications.append(apply_regimen_variant(raw_medication, remaining_index, product_type, context))
        remaining_index //= regimen_variant_count(raw_medication)
    return medications


def medication_plan_signature(medications):
    return tuple(
        tuple(str(medication.get(field, "")).strip() for field in (
            "drugName", "displayName", "specification", "singleDose", "frequency",
            "medicationTime", "treatmentDays",
        ))
        for medication in medications
    )


def source_medication_names(patient):
    value = patient.get("sourceCombinedMedication")
    label = f'{patient["userid"]}关联厂家用药'
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}为空或缺失，停止生成，不自动补药")
    pairs = {"(": ")", "（": "）", "[": "]", "【": "】"}
    stack, names, buffer = [], [], []
    for char in value:
        if char in pairs:
            stack.append(pairs[char])
        elif char in pairs.values():
            if not stack or stack.pop() != char:
                raise ValueError(f"{label}括号不匹配，停止生成")
        if char in "、,，;；\r\n" and not stack:
            if "".join(buffer).strip():
                names.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if stack:
        raise ValueError(f"{label}括号不匹配，停止生成")
    if "".join(buffer).strip():
        names.append("".join(buffer).strip())
    if not 1 <= len(names) <= 5 or len(names) != len(set(names)):
        raise ValueError(f"{label}须为1至5种不同药品，停止生成")
    return names


def evidence_regimen(evidence, context):
    """Only an explicitly selected, complete regimen can supply clinical values."""
    if not isinstance(evidence, list):
        return None
    selected = [entry for entry in evidence if isinstance(entry, dict) and "regimen" in entry]
    if not selected:
        return None
    if len(selected) != 1:
        raise ValueError(f"{context}有多个给药方案，需按适用范围拆分，不能自动选择")
    entry = selected[0]
    if not all(isinstance(entry.get(k), str) and entry[k].strip() for k in ("title", "url", "scope")):
        raise ValueError(f"{context}给药依据须包含title、url、scope")
    regimen = entry["regimen"]
    if not isinstance(regimen, dict) or set(regimen) - set(REGIMEN_FIELDS):
        raise ValueError(f"{context}的regimen仅允许六项给药字段")
    missing = missing_fields(regimen, REGIMEN_FIELDS)
    if missing:
        raise ValueError(f'{context}的regimen缺少{"、".join(missing)}，不能拼接不同方案')
    if not all(isinstance(regimen[k], str) for k in REGIMEN_FIELDS if k != "treatmentDays"):
        raise ValueError(f"{context}的regimen除疗程天数外须为非空文本")
    if type(regimen["treatmentDays"]) is not int or regimen["treatmentDays"] <= 0:
        raise ValueError(f"{context}的regimen疗程天数必须为正整数")
    return regimen


def resolve_monthly_regimens(profile, patients, fixed_source):
    """Compile this batch's shared and disease-specific regimens before patient matching."""
    common = evidence_regimen(profile["evidence"], "baseMedication")
    specific = {plan["id"]: regimen for plan in profile["diseasePlans"]
                if (regimen := evidence_regimen(plan["evidence"], plan["id"])) is not None}
    if not common and not specific:
        return {}
    if (not fixed_source or profile.get("productType") != "用药"
            or not all(profile.get(key) is True for key in ("simulation", "allowSimulation", "allowMedicationSimulation"))
            or any(p["sourceCombinedMedication"].strip() != profile["productName"] for p in patients)):
        raise ValueError("依据中的regimen仅适用于关联厂家固定当前单品种的用药情景")
    base = profile["baseMedication"]
    if base.get("when") or base.get("regimenVariants") or any(p.get("medicationGroups") for p in profile["diseasePlans"]):
        raise ValueError("结构化regimen不能和条件基础药、轮换变体或候选药组混用")
    if specific and any("singleDose" in rule for rule in base.get("ageDoseRules", [])):
        raise ValueError("病种独立regimen与年龄剂量规则并存，请按年龄拆分适用范围")
    if common:
        missing = missing_fields(base, REGIMEN_FIELDS)
        conflicts = [k for k in REGIMEN_FIELDS if k not in missing and base[k] != common[k]]
        if conflicts:
            raise ValueError(f'baseMedication与选定依据冲突：{"、".join(conflicts)}')
    resolved = {}
    for plan in profile["diseasePlans"]:
        if not plan.get("medicationScenario"):
            raise ValueError(f'{plan["id"]}缺少用药情景 medicationScenario')
        regimen = specific.get(plan["id"], common)
        if regimen:
            resolved[plan["id"]] = {**base, **regimen}
    return resolved


def fixed_source_medications(profile, disease_plan, patient, resolved=None):
    candidates = []
    if profile.get("baseMedication"):
        candidates.append((resolved or {}).get(disease_plan["id"], profile["baseMedication"]))
    candidates.extend(profile.get("directProductAdjuncts", []))
    for group in disease_plan.get("medicationGroups", []):
        if matches(patient, group.get("when", {})):
            candidates.extend(group.get("alternatives", []))
    candidates = [item for item in candidates if matches(patient, item.get("when", {}))]
    selected = []
    for name in source_medication_names(patient):
        matched = [item for item in candidates if item.get("drugName") == name]
        if len(matched) != 1:
            raise ValueError(
                f'{patient["userid"]}关联厂家用药“{name}”在当前疾病profile中'
                "缺少可用依据或匹配不唯一，停止生成；不得替换、补充或猜测药名"
            )
        selected.append(matched[0])
    return selected


def _valid_search_candidate(candidate, product_type="用药"):
    if not isinstance(candidate, dict):
        return False
    if (
        candidate.get("role") != "diseaseTreatment"
        or not str(candidate.get("drugName", "")).strip()
        or not str(candidate.get("diseaseRationale", "")).strip()
        or not candidate.get("evidence")
    ):
        return False
    if not all(candidate.get(field) not in (None, "") for field in REQUIRED_MEDICATION_FIELDS):
        return False
    if not re.fullmatch(r"每日\d+次", str(candidate["frequency"])):
        return False
    if not isinstance(candidate["treatmentDays"], int) or candidate["treatmentDays"] <= 0:
        return False
    if ROUTE_WORDS.search(str(candidate["medicationTime"])):
        return False
    try:
        if product_type == "器械":
            validate_discharge_medication(candidate, "自动检索")
        precaution_sections(candidate["precautions"], candidate["drugName"])
        normalize_medication_time(candidate["medicationTime"], candidate["drugName"])
    except ValueError:
        return False
    return all(
        isinstance(item, dict)
        and is_allowed_url(str(item.get("url", "")))
        and str(item.get("title", "")).strip()
        and str(item.get("scope", "")).strip()
        for item in candidate["evidence"]
    )


def device_search_candidates(product_name, disease):
    # Discharge references need not mention the device used during surgery.
    result = {"candidates": [], "incompleteCandidates": [], "sources": [], "errors": [], "queries": []}
    statuses = []
    for terms in ("术后 出院用药 康复 指南", "出院后 药物治疗 用法用量 说明书"):
        query = f'"{disease}" {terms}'
        result["queries"].append(query)
        try:
            response = search_candidates(product_name, disease, query=query)
        except Exception as exc:
            response = {"status": "error", "errors": [str(exc)]}
        statuses.append(response.get("status", "error"))
        for key in ("candidates", "incompleteCandidates", "sources", "errors"):
            result[key].extend(response.get(key, []))
    if result["candidates"]:
        result["status"] = "success"
    elif result["incompleteCandidates"] or "incomplete" in statuses:
        result["status"] = "incomplete"
    else:
        result["status"] = "error" if "error" in statuses else "no_results"
    return result


def device_group_gap(profile, plan, patient):
    _, minimum = disease_plan_minimums(plan, profile)
    try:
        groups = safe_group_alternatives(plan, patient)
    except ValueError as exc:
        return str(exc).removeprefix(str(patient["userid"]))
    names = {item["drugName"] for _, alternatives in groups for item in alternatives}
    available = min(len(groups), len(names))
    if available < minimum:
        return f"筛选后至多{available}种疾病治疗药，至少需要{minimum}种"
    return None


def device_draft_gaps(profile):
    gaps = [] if profile.get("evidence") else ["器械适用范围依据"]
    for plan in profile.get("diseasePlans") or []:
        missing = []
        if not plan.get("evidence"):
            missing.append("病种依据")
        scenario = plan.get("medicationScenario") or {}
        if not scenario.get("assumptions") or not scenario.get("rationale"):
            missing.append("康复用药情景")
        if missing and not plan.get("medicationGroups"):
            missing.append("出院候选药组")
        if missing:
            gaps.append(f'{plan.get("id")}：{"、".join(missing)}')
    for rule in profile.get("simulatedSurgeryRules", []):
        if not rule.get("surgeryName") or not rule.get("assumptions") or not rule.get("rationale"):
            gaps.append(f'{rule.get("when", {}).get("diseaseEqualsAny", [])}：术式情景')
    return gaps


def maybe_search_and_extend_profile(profile, patients, search_fn=None, audit_path=None):
    search_enabled = os.environ.get("AUTO_MEDICATION_SEARCH", "1") != "0"
    updated_profile = copy.deepcopy(profile)
    audit = []
    if not search_enabled:
        audit.append({"status": "disabled"})
        return updated_profile, audit

    device = profile.get("productType") == "器械"
    search_fn = search_fn or (device_search_candidates if device else search_candidates)
    device_gaps = defaultdict(int)
    plan_counts = defaultdict(int)
    if device:
        for person in patients:
            plan = choose_disease_plan(updated_profile, person)
            plan_counts[str(plan["id"])] += 1
            if device_group_gap(updated_profile, plan, person):
                device_gaps[(str(plan["id"]), person["disease"])] += 1
    searched_plans = set()
    for patient in patients:
        disease_plan = choose_disease_plan(updated_profile, patient)
        plan_id = str(disease_plan["id"])
        key = (plan_id, patient["disease"]) if device else plan_id
        if key in searched_plans:
            continue
        searched_plans.add(key)
        if device:
            needs_search = bool(device_gaps[key])
        else:
            selected_groups = safe_group_alternatives(disease_plan, patient)
            _, minimum_disease = disease_plan_minimums(disease_plan, updated_profile)
            needs_search = len(selected_groups) < minimum_disease
        if not needs_search:
            audit.append({"planId": plan_id, "disease": patient["disease"], "status": "not_needed"})
            continue

        try:
            result = search_fn(updated_profile["productName"], patient["disease"])
        except Exception as exc:
            result = {"status": "error", "candidates": [], "sources": [], "errors": [f"检索器异常：{exc}"]}
        record = {
            "planId": plan_id,
            "disease": patient["disease"],
            "status": result.get("status", "error") if isinstance(result, dict) else "error",
            "candidateCount": 0,
            "incompleteCandidateCount": len(result.get("incompleteCandidates", [])) if isinstance(result, dict) else 0,
            "sources": result.get("sources", []) if isinstance(result, dict) else [],
            "errors": result.get("errors", []) if isinstance(result, dict) else ["检索器返回结果无效"],
        }
        if isinstance(result, dict):
            valid_candidates = [
                candidate for candidate in result.get("candidates", [])
                if _valid_search_candidate(candidate, profile.get("productType", "用药"))
            ]
            if device:
                record["queries"] = result.get("queries", [])
                record["affectedCount"] = device_gaps[key]
                record["incompleteCandidates"] = result.get("incompleteCandidates", [])
                record["searchStatus"] = record["status"]
                valid_candidates = list({c["drugName"]: c for c in valid_candidates}.values())
                # Never append an extra drug to the entire plan for a subgroup's gap.
                if device_gaps[key] != plan_counts[plan_id] or (valid_candidates and result.get("queries")):
                    if valid_candidates:
                        record["status"] = "review_candidates"
                    record["reviewCandidates"] = valid_candidates
                    audit.append(record)
                    continue
            record["candidateCount"] = len(valid_candidates)
            if valid_candidates:
                existing_names = {
                    str(item.get("drugName", ""))
                    for group in disease_plan.get("medicationGroups", [])
                    for item in group.get("alternatives", [])
                }
                for index, candidate in enumerate(valid_candidates, start=1):
                    if candidate["drugName"] in existing_names:
                        continue
                    disease_plan["medicationGroups"].append({
                        "id": f"auto-search-{plan_id}-{index}",
                        "when": {},
                        "required": True,
                        "alternatives": [candidate],
                    })
                    existing_names.add(candidate["drugName"])
                record["status"] = "success" if record["candidateCount"] else "incomplete"
            elif record["status"] == "success":
                record["status"] = "incomplete"
        audit.append(record)

    if audit_path:
        target = Path(audit_path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"searchEnabled": search_enabled, "searchAudit": audit}, ensure_ascii=False, indent=2), encoding="utf-8")
    return updated_profile, audit


def check_monthly_coverage(profile, patients, check_fixed, require_scenario=False, resolved=None):
    """Collect every affected disease before search or workbook generation."""
    problems = defaultdict(int)
    covered = defaultdict(int)
    for person in patients:
        disease = person["disease"]
        try:
            plan = choose_disease_plan(profile, person)
        except ValueError as exc:
            problems[(disease, str(exc).removeprefix(f'{person["userid"]}的疾病{disease}'))] += 1
            continue
        covered[disease] += 1
        if require_scenario:
            try:
                if not medication_scenario_audit(profile, plan, person, []):
                    raise ValueError(f'{plan["id"]}缺少用药情景 medicationScenario')
            except ValueError as exc:
                problems[(disease, str(exc).removeprefix(str(person["userid"])))] += 1
        if check_fixed:
            try:
                drugs = fixed_source_medications(profile, plan, person, resolved)
            except ValueError as exc:
                problems[(disease, str(exc).removeprefix(str(person["userid"])))] += 1
                continue
            for drug in drugs:
                try:
                    validated_medication(apply_regimen_variant(drug, 0), person)
                except ValueError as exc:
                    problems[(disease, str(exc).removeprefix(str(person["userid"])))] += 1
    if problems:
        detail = "；".join(f"{disease}（{count}人）：{issue}" for (disease, issue), count in problems.items())
        action = ("系统演示：由AI回查公开资料，补齐配置和情景后重跑，无需用户提供临床确认材料"
                  if require_scenario else "请按依据修正本批配置并重跑")
        raise ValueError(f"全批{len(patients)}人，唯一匹配{sum(covered.values())}人。{detail}。{action}")
    return dict(covered)


def build_verified_pair(target, directory, payload):
    scripts = Path(__file__).resolve().parent
    assets = scripts.parent / "assets"
    directory.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="monthly-", dir=directory.resolve()))

    def node(name, *args):
        subprocess.run([os.environ.get("NODE_BINARY") or "node", scripts / name, "--payload", target, *args],
                       check=True, stdout=subprocess.DEVNULL, env={**os.environ, "PYTHON_BINARY": sys.executable})

    node("build_workbooks.mjs", "--reminder-template", assets / "medication-reminder-template.xlsx",
         "--medication-template", assets / "medication-list-template.xlsx", "--output-dir", out)
    qc = load_json(out / "qc.json")
    files = [Path(qc["outputs"][key]).resolve(strict=True) for key in ("reminderOutputPath", "medicationOutputPath")]
    if qc["status"] != "passed" or len(set(files)) != 2 or any(f.parent != out or f.suffix != ".xlsx" for f in files):
        raise ValueError("本次未构建两份独立工作簿")
    report = out / "verification.json"
    node("verify_workbooks.mjs", "--reminder", files[0], "--medication", files[1], "--report", report)
    result = load_json(report)
    previews = [out / f"{book}-{part}.png" for book in ("reminder", "medication") for part in ("first", "middle", "last")]
    if (result["status"] != "passed" or result["patientCount"] != len(payload["patients"])
            or result["reminderRows"] != len(payload["patients"]) or result["medicationRows"] != len(payload["medicationItems"])
            or not result["exactUseridOrderMatch"] or not result["medicationMappingMatch"]
            or not all(f.is_file() and f.stat().st_size for f in previews)):
        raise ValueError("本批工作簿、人数、药品映射或六张预览校验失败")
    return {"outputs": qc["outputs"], "verification": str(report), "previews": list(map(str, previews))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--patients", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--workbooks-dir", type=Path, help="生成后立即构建两表并独立验证")
    args = parser.parse_args()
    extracted = load_json(args.patients)
    profile = load_json(args.profile)
    patients = extracted["patients"]
    target = Path(args.output).expanduser().resolve()
    audit_path = target.with_name("search-audit.json")
    inputs = {Path(p).expanduser().resolve() for p in (args.patients, args.profile)}
    if target in inputs or audit_path in inputs or target == audit_path or target.suffix.lower() in {".xlsx", ".xlsm"}:
        parser.error("请使用独立的 payload.json，不能覆盖输入、工作簿或检索记录")
    if not patients:
        parser.error("患者清单为空，无法生成工作簿")
    combined_medication_source = extracted.get("combinedMedicationSource", "generated")
    if combined_medication_source not in {"generated", "关联厂家用药"}:
        raise ValueError("联合用药来源无效")
    if combined_medication_source == "关联厂家用药":
        for patient in patients:
            if not isinstance(patient.get("sourceCombinedMedication"), str):
                raise ValueError(f'{patient["userid"]}缺少关联厂家用药原值，不能自动生成该字段')

    if (profile.get("productType") == "用药" and profile.get("simulation") is True
            and profile.get("allowSimulation") is True and profile.get("allowMedicationSimulation") is True):
        missing_sources = [] if profile.get("evidence") else ["产品"]
        missing_sources.extend(plan.get("id", "疾病方案") for plan in profile.get("diseasePlans", [])
                               if not plan.get("evidence"))
        if missing_sources:
            parser.error(f"系统演示：由AI检索公开资料并回填以下evidence：{'、'.join(missing_sources)}。"
                         "分别记录适用范围与演示假设，无需用户提供临床确认材料")
    device_demo = (profile.get("productType") == "器械" and args.workbooks_dir
                   and profile.get("simulation") is True and profile.get("allowSimulation") is True
                   and profile.get("allowMedicationSimulation") is True)
    if device_demo:
        gaps = device_draft_gaps(profile)
        if gaps:
            parser.error("器械待继续查证：" + "；".join(gaps)
                         + "。由AI按researchTasks.deviceResearch逐病种检索正文、回填并重跑，不能据此判定药品不足。")
    validate_profile(profile)
    if profile.get("productType") not in {"用药", "器械"}:
        raise ValueError("产品类型仅支持用药或器械")
    product_name = str(profile.get("productName", "")).strip()
    if not product_name:
        raise ValueError("产品名称为空")
    company_name = str(profile.get("companyName", "")).strip()
    special_device_company = company_name == SPECIAL_DEVICE_COMPANY and profile["productType"] == "器械"
    if not profile.get("evidence"):
        raise ValueError("product profile必须记录至少一条权威依据")
    if profile["productType"] == "用药" and profile.get("baseMedication", {}).get("drugName") != product_name:
        raise ValueError("用药产品必须作为baseMedication且名称完全一致")

    combined_medication_source = effective_combined_medication_source(
        combined_medication_source, patients, company_name, profile["productType"], product_name,
    )
    fixed_source = combined_medication_source == "关联厂家用药"
    resolved = resolve_monthly_regimens(profile, patients, fixed_source)
    coverage = None
    if profile["productType"] == "用药" or args.workbooks_dir:
        if args.workbooks_dir and profile.get("allowSimulation") is not False:
            if profile.get("allowMedicationSimulation") is not True or profile.get("simulation") is not True:
                parser.error("情景配置须显式启用 simulation 和 allowMedicationSimulation，真实记录请使用原始处方流程")
        coverage = check_monthly_coverage(
            profile, patients, check_fixed=bool(args.workbooks_dir and fixed_source),
            require_scenario=bool(args.workbooks_dir and profile.get("allowSimulation") is not False),
            resolved=resolved,
        )
    if fixed_source:
        search_audit = []
    else:
        profile, search_audit = maybe_search_and_extend_profile(profile, patients, audit_path=audit_path)
    validate_profile(profile)
    if device_demo and not fixed_source:
        gaps = defaultdict(int)
        for person in patients:
            plan = choose_disease_plan(profile, person)
            gap = device_group_gap(profile, plan, person)
            if gap:
                gaps[(person["disease"], plan["id"], gap)] += 1
        if gaps:
            detail = "；".join(f"{disease}（{count}人，{plan_id}）：{issue}"
                              for (disease, plan_id, issue), count in gaps.items())
            parser.error(f"器械待继续查证：{detail}。由AI核对searchAudit及原文，按病种和人群补查并修正后重跑；"
                         "禁用检索、网络失败或解析不完整不等于证据不足，不得凑数。")

    records, medication_items, reviewed_patients = [], [], []
    medication_plan_signatures = []
    disease_medication_names_by_userid = {}
    minimum_combined_by_userid = {}
    minimum_disease_by_userid = {}
    medication_count_rationale_by_userid = {}
    combination_counters = defaultdict(int)
    surgery_simulation_audit = []
    medication_simulation_audit = []
    for patient in patients:
        raw_medications = []
        if profile.get("baseMedication"):
            raw_medications.append(profile["baseMedication"])
        raw_medications.extend(profile.get("directProductAdjuncts", []))

        disease_plan = choose_disease_plan(profile, patient)
        minimum_combined, minimum_disease = disease_plan_minimums(disease_plan, profile)
        selected_groups = [] if fixed_source else safe_group_alternatives(disease_plan, patient)
        combination_key = (
            disease_plan["id"],
            tuple(
                (str(group.get("id", "")), tuple(item["drugName"] for item in alternatives))
                for group, alternatives in selected_groups
            ),
        )
        combination_index = combination_counters[combination_key]
        combination_counters[combination_key] += 1
        disease_combination_count = medication_combination_count(selected_groups)
        disease_medications = choose_medication_combination(
            selected_groups, combination_index % disease_combination_count
        )
        if not fixed_source and len(disease_medications) < minimum_disease:
            raise ValueError(
                f'{patient["userid"]}（疾病：{patient["disease"]}）匹配疾病方案{disease_plan["id"]}后'
                f'仅生成疾病治疗药{len(disease_medications)}种，至少需要{minimum_disease}种；'
                "直接产品辅助品不计入数量，请补充有疾病依据且通过过敏/禁忌筛选的候选药"
            )
        if not fixed_source and profile["productType"] != "用药" and not disease_medications and not disease_plan["allowProductOnly"]:
            raise ValueError(f'{patient["userid"]}的疾病方案{disease_plan["id"]}未生成联合药且未允许产品单药')
        disease_medication_names_by_userid[patient["userid"]] = [item["drugName"] for item in disease_medications]
        raw_medications.extend(disease_medications)
        if fixed_source:
            raw_medications = fixed_source_medications(profile, disease_plan, patient, resolved)
            disease_medications = [item for item in raw_medications if item.get("role") == "diseaseTreatment"
                                   and item["drugName"] != product_name]
            disease_medication_names_by_userid[patient["userid"]] = [item["drugName"] for item in disease_medications]
            if profile["productType"] == "用药":
                minimum_combined, minimum_disease = len(raw_medications), len(disease_medications)
            elif len(disease_medications) < minimum_disease:
                raise ValueError(f'{patient["userid"]}关联厂家用药中器械疾病治疗药不足{minimum_disease}种，停止生成')

        if not raw_medications:
            raise ValueError(f'{patient["userid"]}没有生成任何用药')
        variant_index = combination_index // disease_combination_count
        raw_medications = apply_regimen_variants(
            raw_medications, 0 if fixed_source else variant_index, profile["productType"], patient["userid"],
        )
        ensure_medications_safe_for_allergy(raw_medications, patient)
        medications = [validated_medication(raw, patient) for raw in raw_medications]
        if fixed_source:
            for medication in medications:
                medication["precautions"] = append_precaution_note(
                    medication["precautions"], "用药观察",
                    "仅针对关联厂家列明药品生成提醒，不代表完整治疗方案；需经医师或药师审核",
                    f'{patient["userid"]}药品{medication["drugName"]}',
                )
        names = [item["drugName"] for item in medications]
        if len(names) != len(set(names)):
            raise ValueError(f'{patient["userid"]}联合用药出现重复药品')
        if len(names) > 5:
            raise ValueError(f'{patient["userid"]}联合用药超过5项，需人工复核')
        if profile["productType"] == "器械" and product_name in names:
            raise ValueError(f'{patient["userid"]}器械产品不能计入联合用药药品数')
        if len(names) < minimum_combined:
            raise ValueError(
                f'{patient["userid"]}（疾病：{patient["disease"]}）匹配疾病方案{disease_plan["id"]}后'
                f'联合用药{len(names)}种，至少需要{minimum_combined}种'
            )

        medication_audit = medication_scenario_audit(profile, disease_plan, patient, names)
        if medication_audit:
            if fixed_source and profile["productType"] == "用药" and names == [product_name]:
                medication_audit["regimen"] = {key: medications[0][key] for key in REGIMEN_FIELDS}
            medication_simulation_audit.append(medication_audit)
        surgery_name, surgery_audit = resolve_surgery(profile, patient)
        if surgery_audit:
            surgery_simulation_audit.append(surgery_audit)
        prescription_list = " + ".join(prescription_entry(item) for item in medications)
        if special_device_company and product_name in prescription_list:
            raise ValueError(f'{patient["userid"]}处方清单不能包含当前产品名称：{product_name}')
        records.append({
            "userid": patient["userid"],
            "combinedMedication": names,
            "prescriptionList": prescription_list,
            "surgeryName": surgery_name,
        })
        minimum_combined_by_userid[patient["userid"]] = minimum_combined
        minimum_disease_by_userid[patient["userid"]] = minimum_disease
        medication_count_rationale_by_userid[patient["userid"]] = str(
            "关联厂家用药限定品种，仅生成所列药品提醒，不代表完整治疗方案" if fixed_source
            else disease_plan.get("medicationCountRationale", "")
        ).strip()
        for medication, raw in zip(medications, raw_medications):
            medication_items.append({
                "userid": patient["userid"],
                **{field: medication[field] for field in [
                    "drugName", "displayName", "specification", "singleDose", "frequency",
                    "medicationTime", "treatmentDays", "precautions",
                ]},
                **({
                    "careStage": raw["careStage"],
                    "dischargeRationale": raw["dischargeRationale"],
                    "dischargeEvidence": raw["evidence"],
                } if profile["productType"] == "器械" else {}),
            })
        if patient.get("sourceConfirmationTime"):
            try:
                confirmed_at = datetime.fromisoformat(patient["sourceConfirmationTime"])
            except ValueError as exc:
                raise ValueError(f'{patient["userid"]}用药方案确认时间无效：{patient["sourceConfirmationTime"]}') from exc
        else:
            if not patient.get("activateTime"):
                raise ValueError(f'{patient["userid"]}缺少激活日期或用药方案确认时间')
            activated_at = datetime.fromisoformat(patient["activateTime"])
            confirmed_at = confirmation_time(patient["userid"], activated_at)
        days = sorted(set(item["treatmentDays"] for item in medications))
        cycle = "、".join(f"{value}天" for value in days)
        reviewed_patients.append({
            **patient,
            "confirmationTime": confirmed_at.strftime("%Y-%m-%d %H:%M:%S"),
            "medicationPlan": "、".join(
                f'{item["displayName"]}{medication_plan_dose(item["singleDose"])}'
                for item in medications
            ),
            "medicationCycle": cycle,
        })
        medication_plan_signatures.append(medication_plan_signature(medications))

    unique_medication_plan_count = len(set(medication_plan_signatures))
    minimum_unique_plan_count = minimum_unique_medication_plan_count(len(patients))
    unique_plan_target_met = unique_medication_plan_count >= minimum_unique_plan_count

    userids = [patient["userid"] for patient in patients]
    if [record["userid"] for record in records] != userids:
        raise AssertionError("records userid顺序不一致")
    output = {
        "meta": {
            "source": extracted["source"],
            "sourceTitle": extracted.get("title", ""),
            "companyName": company_name,
            "productType": profile["productType"],
            "productName": product_name,
            "consumableName": product_name if special_device_company else "",
            "simulation": bool(profile.get("simulation", False) or surgery_simulation_audit or medication_simulation_audit),
            "surgerySimulationAudit": surgery_simulation_audit,
            "medicationSimulationAudit": medication_simulation_audit,
            "patientCount": len(patients),
            "inputFormat": extracted.get("inputFormat", "monthlyPatient18"),
            "combinedMedicationSource": combined_medication_source,
            "searchEnabled": not fixed_source and os.environ.get("AUTO_MEDICATION_SEARCH", "1") != "0",
            "searchAudit": search_audit,
            "monthLabel": max(
                (
                    extracted["summary"].get("activationMonths")
                    or extracted["summary"].get("confirmationMonths")
                    or {"": 0}
                ),
                key=(
                    extracted["summary"].get("activationMonths")
                    or extracted["summary"].get("confirmationMonths")
                    or {"": 0}
                ).get,
            ),
            "evidence": profile["evidence"],
            "medicationResearchByPlan": {
                plan["id"]: plan["evidence"] for plan in profile["diseasePlans"]
                if plan.get("medicationScenario") and profile["productType"] == "用药"
            },
            **({
                "allowSimulation": profile.get("allowSimulation") is not False,
                "minimumCombinedMedicationCount": device_medication_minimum(profile),
                "minimumDiseaseMedicationCount": device_medication_minimum(profile),
            } if profile["productType"] == "器械" else {
                "minimumCombinedMedicationCount": MIN_COMBINED_MEDICATION_COUNT,
                "minimumDiseaseMedicationCount": MIN_DISEASE_MEDICATION_COUNT,
            }),
            "minimumCombinedMedicationCountByUserid": minimum_combined_by_userid,
            "minimumDiseaseMedicationCountByUserid": minimum_disease_by_userid,
            "medicationCountRationaleByUserid": medication_count_rationale_by_userid,
            "minimumUniqueMedicationPlanCount": minimum_unique_plan_count,
            "uniqueMedicationPlanCount": unique_medication_plan_count,
            "uniqueMedicationPlanPriority": "recommended",
            "uniqueMedicationPlanTargetMet": unique_plan_target_met,
            "uniqueMedicationPlanShortfall": max(minimum_unique_plan_count - unique_medication_plan_count, 0),
            "diseaseMedicationNamesByUserid": disease_medication_names_by_userid,
        },
        "patients": reviewed_patients,
        "records": records,
        "medicationItems": medication_items,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    distribution = {str(count): sum(len(record["combinedMedication"]) == count for record in records) for count in sorted(set(map(lambda r: len(r["combinedMedication"]), records)))}
    summary = {"patientCount": len(patients), "medicationRows": len(medication_items), "medicationCountDistribution": distribution}
    if coverage is not None:
        summary["matchedByDisease"] = coverage
    if args.workbooks_dir:
        summary.update(build_verified_pair(target, args.workbooks_dir.expanduser(), output))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
