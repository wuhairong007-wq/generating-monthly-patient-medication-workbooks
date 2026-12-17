#!/usr/bin/env python3
import argparse
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import openpyxl

from medication_fields import effective_combined_medication_source


EXPECTED_HEADERS = [
    "序号", "患者唯一标识", "姓名", "激活日期", "性别", "年龄", "联系电话", "所属地区",
    "疾病", "既往过敏史", "AI用药提醒次数", "AI随访次数", "症状自评完成次数",
    "患教内容阅读次数", "AI服务使用概况", "本月是否发生不良反应（AE）", "AE严重程度分级", "患者标签",
]
MONTHLY_HEADERS_WITHOUT_EDUCATION = [
    header for header in EXPECTED_HEADERS if header != "患教内容阅读次数"
]
REMINDER_HEADERS = [
    "序号", "患者唯一标识", "姓名", "性别", "年龄", "疾病", "既往过敏史", "联合用药",
    "用药方案确认时间", "用药方案", "用药周期", "方案链接", "本月是否发生不良反应（AE）",
]
REMINDER_SURGERY_HEADERS = REMINDER_HEADERS[:7] + ["手术名称"] + REMINDER_HEADERS[7:]
REMINDER_CONSUMABLE_HEADERS = REMINDER_HEADERS[:7] + ["手术名称", "耗材名称"] + REMINDER_HEADERS[7:]
SOURCE_METADATA_HEADERS = ["用户类型", "来源任务ID", "来源月份"]
REMINDER_SOURCE_HEADERS = REMINDER_HEADERS[:7] + SOURCE_METADATA_HEADERS + REMINDER_HEADERS[7:]
REMINDER_SOURCE_SURGERY_HEADERS = (
    REMINDER_HEADERS[:7] + SOURCE_METADATA_HEADERS + ["手术名称"] + REMINDER_HEADERS[7:]
)
REMINDER_REVIEWED_HEADERS = (
    REMINDER_HEADERS[:7] + SOURCE_METADATA_HEADERS + ["手术方案"] + REMINDER_HEADERS[7:]
)
REMINDER_SOURCE_OUTPUT_HEADERS = (
    REMINDER_HEADERS[:7]
    + SOURCE_METADATA_HEADERS
    + ["手术名称", "耗材名称"]
    + REMINDER_HEADERS[7:]
)
REMINDER_INPUT_FORMATS = {
    "medicationReminder13", "medicationReminder14", "medicationReminder15",
    "medicationReminder16", "medicationReminder17", "medicationReminder18",
}


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalize_patient_tag(value):
    tag = as_text(value)
    return "正常" if tag == "无" else tag


def as_datetime(value, userid, label="激活日期"):
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    try:
        return datetime.fromisoformat(as_text(value))
    except ValueError as exc:
        raise ValueError(f"{userid}{label}无效：{value}") from exc


def monthly_draft(data, company, product, product_type="用药"):
    fixed = data["combinedMedicationSource"] == "关联厂家用药"
    single = fixed and all(p["sourceCombinedMedication"].strip() == product for p in data["patients"])
    plans = []
    for index, disease in enumerate(data["summary"]["diseaseCounts"], 1):
        plans.append({
            "id": f"plan-{index}", "when": {"diseaseEqualsAny": [disease]},
            "evidence": [], "allowProductOnly": False, "medicationGroups": [],
            "medicationScenario": {"assumptions": [], "rationale": ""},
        })
    if product_type == "器械":
        for plan in plans:
            plan.update(minimumCombinedMedicationCount=1, minimumDiseaseMedicationCount=1)
        return dict(schemaVersion=2, companyName=company, productType=product_type, productName=product,
                    simulation=True, allowSimulation=True, allowMedicationSimulation=True,
                    evidence=[], directProductAdjuncts=[], diseasePlans=plans, surgeryRules=[],
                    simulatedSurgeryRules=[dict(when=plan["when"], surgeryName="", assumptions=[], rationale="")
                                           for plan in plans], globalNotes=[])
    drug = dict.fromkeys(("specification", "singleDose", "route", "frequency", "medicationTime"), "")
    drug.update(drugName=product, treatmentDays=None, avoidIfAllergyContains=[], ageDoseRules=[],
                precautions=dict.fromkeys(("饮食禁忌", "合并用药", "用药观察", "储存保存"), ""))
    if single:
        for plan in plans:
            disease = plan["when"]["diseaseEqualsAny"][0]
            plan["medicationScenario"]["assumptions"] = [
                f"仅在{disease}对应的治疗阶段适用{product}时考虑本提醒；厂家列不证明实际处方或给药条件已满足",
            ]
            plan.update(allowProductOnly=True, minimumCombinedMedicationCount=1,
                        minimumDiseaseMedicationCount=0,
                        medicationCountRationale="仅提醒厂家列出的单一品种，不代表完整治疗方案")
    return dict(schemaVersion=2, companyName=company, productType="用药", productName=product,
                simulation=True, allowSimulation=True, allowMedicationSimulation=True,
                evidence=[], baseMedication=drug, directProductAdjuncts=[], diseasePlans=plans,
                surgeryRules=[], globalNotes=[])


def research_tasks(draft):
    """Local instructions for the assistant. Never forward raw workbook cells to a search service."""
    if draft["productType"] == "器械":
        return {
            "product": draft["productName"], "productType": "器械",
            "action": "默认系统演示，无需再次确认。AI查证器械适用范围、术式和各病种出院后康复用药。仅检索公开术语。",
            "plans": {p["id"]: p["when"]["diseaseEqualsAny"] for p in draft["diseasePlans"]},
            "writeTo": "逐病种补齐evidence、medicationScenario和medicationGroups；填好simulatedSurgeryRules，已有可靠术式则移入surgeryRules。",
            "medicationFields": ["careStage=postDischarge", "dischargeRationale", "evidence", "specification",
                                 "singleDose", "route", "frequency", "medicationTime", "treatmentDays", "precautions"],
            "constraints": "器械演示每人1至5种有依据的出院后疾病治疗药，固定品种不增减；保留过敏禁忌检查。完成后直接生成校验两表。",
        }
    drug = draft["baseMedication"]
    return {
        "purpose": "系统演示，非医嘱",
        "action": "由AI直接检索公开资料并回填本批配置，无需用户提交临床确认材料。仅用规范药名、病名检索。重跑以当前源表为准，无需再次确认授权或修正内容。检查本批过敏、禁忌等冲突，校验通过直接交付两表。",
        "product": draft["productName"],
        "productFields": [key for key, value in drug.items() if value is None or value == ""],
        "precautions": list(drug["precautions"]),
        "plans": {plan["id"]: plan["when"]["diseaseEqualsAny"] for plan in draft["diseasePlans"]},
        "writeTo": "公开资料写入evidence，演示前提和取值理由写入medicationScenario，给药字段填入baseMedication或对应候选药",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--profile-draft", type=Path)
    parser.add_argument("--product-type", choices=("用药", "器械"), default="用药")
    parser.add_argument("--company")
    parser.add_argument("--product")
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    if args.profile_draft:
        if not (args.company or "").strip() or not (args.product or "").strip():
            parser.error("生成用药配置草稿需要 --company 和 --product")
        draft = args.profile_draft.expanduser().resolve()
        if draft in (source, output) or draft.exists():
            parser.error("请在新任务目录创建配置，不能覆盖已有文件")
    if output == source:
        parser.error("提取结果不能覆盖依据文件")
    if not source.is_file():
        raise FileNotFoundError(source)

    workbook = openpyxl.load_workbook(source, read_only=True, data_only=True, keep_links=False)
    sheet = workbook.worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    try:
        title_row = next(rows)
        header_row = next(rows)
    except StopIteration as exc:
        raise ValueError("患者文件至少需要标题行、表头行和数据行") from exc
    headers = [as_text(value) for value in header_row]
    monthly_layouts = (EXPECTED_HEADERS, MONTHLY_HEADERS_WITHOUT_EDUCATION)
    monthly_manufacturer_layout = (
        headers.count("关联厂家用药") == 1
        and [header for header in headers if header != "关联厂家用药"] in monthly_layouts
    )
    matching_headers = headers
    preserve_manufacturer_medication = "联合用药" not in headers and "关联厂家用药" in headers
    if preserve_manufacturer_medication:
        matching_headers = [
            "联合用药" if header == "关联厂家用药" else header
            for header in headers
        ]
    if monthly_manufacturer_layout:
        input_format = "monthlyPatient19"
    elif matching_headers in monthly_layouts:
        input_format = "monthlyPatient18"
    elif matching_headers == REMINDER_HEADERS:
        input_format = "medicationReminder13"
    elif matching_headers == REMINDER_SURGERY_HEADERS:
        input_format = "medicationReminder14"
    elif matching_headers == REMINDER_CONSUMABLE_HEADERS:
        input_format = "medicationReminder15"
    elif matching_headers == REMINDER_SOURCE_HEADERS:
        input_format = "medicationReminder16"
    elif matching_headers in (REMINDER_SOURCE_SURGERY_HEADERS, REMINDER_REVIEWED_HEADERS):
        input_format = "medicationReminder17"
    elif matching_headers == REMINDER_SOURCE_OUTPUT_HEADERS:
        input_format = "medicationReminder18"
    else:
        raise ValueError(f"第二行表头不符合17/18/19列月度源表（患教内容阅读次数可选）或13/14/15/16/17/18列用药提醒契约：{headers}")

    patients = []
    seen = set()
    # Keep the layout header, but exclude link values even when deciding whether a row is empty.
    columns = [(i, name) for i, name in enumerate(headers) if name != "方案链接"]
    for values in rows:
        row = {name: values[i] for i, name in columns}
        if not any(value is not None for value in row.values()):
            continue
        userid = as_text(row["患者唯一标识"])
        if not userid:
            raise ValueError("发现空userid")
        if userid in seen:
            raise ValueError(f"发现重复userid：{userid}")
        seen.add(userid)

        age_raw = row["年龄"]
        try:
            age = int(age_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{userid}年龄无效：{age_raw}") from exc
        if age < 0 or age > 120 or float(age_raw) != age:
            raise ValueError(f"{userid}年龄无效：{age_raw}")
        if input_format in {"monthlyPatient18", "monthlyPatient19"}:
            activated_at = as_datetime(row["激活日期"], userid)
            confirmation_time = ""
        else:
            source_confirmation = as_datetime(row["用药方案确认时间"], userid, "用药方案确认时间")
            activated_at = None
            confirmation_time = source_confirmation.strftime("%Y-%m-%d %H:%M:%S")
        gender = as_text(row["性别"])
        if gender not in {"男", "女"}:
            raise ValueError(f"{userid}性别无效：{gender}")
        disease = as_text(row["疾病"])
        if not disease:
            raise ValueError(f"{userid}疾病为空")

        patient = {
            "sequence": int(row["序号"]),
            "userid": userid,
            "patientName": as_text(row["姓名"]),
            "activateTime": activated_at.strftime("%Y-%m-%d %H:%M:%S") if activated_at else "",
            "gender": gender,
            "age": age,
            "disease": disease,
            "allergyHistory": as_text(row["既往过敏史"]) or "无",
            "userType": as_text(row.get("用户类型")),
            "sourceTaskId": as_text(row.get("来源任务ID")),
            "sourceMonth": as_text(row.get("来源月份")),
            "adverseEvent": as_text(row["本月是否发生不良反应（AE）"]) or "否",
            "adverseEventGrade": as_text(row.get("AE严重程度分级")),
            "patientTags": normalize_patient_tag(row.get("患者标签")),
        }
        if input_format in REMINDER_INPUT_FORMATS:
            patient["sourceConfirmationTime"] = confirmation_time
            patient["confirmationTime"] = confirmation_time
        if preserve_manufacturer_medication:
            value = row["关联厂家用药"]
            patient["sourceCombinedMedication"] = "" if value is None else str(value)
        patients.append(patient)

    if not patients:
        raise ValueError("患者文件没有数据行")
    activation_months = Counter(p["activateTime"][:7] for p in patients if p["activateTime"])
    confirmation_months = Counter(
        p["sourceConfirmationTime"][:7] for p in patients if p.get("sourceConfirmationTime")
    )
    payload = {
        "source": str(source),
        "title": as_text(title_row[0] if title_row else ""),
        "headers": headers,
        "inputFormat": input_format,
        "combinedMedicationSource": "关联厂家用药" if preserve_manufacturer_medication else "generated",
        "patients": patients,
        "summary": {
            "patientCount": len(patients),
            "distinctUseridCount": len(seen),
            "diseaseCounts": dict(Counter(p["disease"] for p in patients)),
            "genderCounts": dict(Counter(p["gender"] for p in patients)),
            "allergyCounts": dict(Counter(p["allergyHistory"] for p in patients)),
            "adverseEventCounts": dict(Counter(p["adverseEvent"] for p in patients)),
            "ageMin": min(p["age"] for p in patients),
            "ageMax": max(p["age"] for p in patients),
            "activationMonths": dict(activation_months),
            "confirmationMonths": dict(confirmation_months),
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = dict(payload["summary"])
    if args.profile_draft:
        draft.parent.mkdir(parents=True, exist_ok=True)
        profile = monthly_draft(payload, args.company, args.product, args.product_type)
        with draft.open("x", encoding="utf-8") as stream:
            json.dump(profile, stream, ensure_ascii=False, indent=2)
        summary["researchTasks"] = research_tasks(profile)
        source_type = payload["combinedMedicationSource"]
        effective_source = effective_combined_medication_source(
            source_type, patients, args.company.strip(), args.product_type, args.product.strip(),
        )
        if effective_source != source_type:
            summary["researchTasks"]["constraints"] = (
                "整批厂家列仅登记当前器械，归入耗材名称，联合用药独立生成；"
                "器械演示每人须有1至5种有依据的出院后疾病治疗药，保留过敏禁忌检查。"
            )
        if args.product_type == "器械":
            tasks = summary["researchTasks"]
            tasks["deviceResearch"] = {
                "medicationSource": effective_source,
                "product": "查器械注册范围与使用阶段；仅用于耗材和术式核对",
                "plans": [
                    {
                        "planId": plan_id, "disease": disease,
                        "count": summary["diseaseCounts"][disease],
                        "surgery": "查适用术式，补齐实际规则或术式情景、前提和理由",
                        "medications": ("查固定品种的出院适用性，不增减药品"
                                        if effective_source == "关联厂家用药"
                                        else "按病种和术式查出院后康复指征及可联用候选，"
                                             "包括有续治指征的抗菌药和有联用依据的额外镇痛药；"
                                             "逐药查说明书并保留启用条件"),
                    }
                    for plan_id, diseases in tasks["plans"].items() for disease in diseases
                ],
                "next": "立即查阅正文并回填全部病种，未检索或解析失败须继续补查。完成后用 --workbooks-dir 生成并校验两表。",
            }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
