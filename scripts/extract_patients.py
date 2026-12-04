#!/usr/bin/env python3
import argparse
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import openpyxl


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)

    workbook = openpyxl.load_workbook(source, read_only=True, data_only=True)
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
    for values in rows:
        if not any(value is not None for value in values):
            continue
        row = dict(zip(headers, values))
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
    print(json.dumps(payload["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
