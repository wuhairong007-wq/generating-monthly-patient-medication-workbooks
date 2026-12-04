#!/usr/bin/env python3
import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path


TARGET_TAGS = {
    "轻度患者": ("轻度", "否"),
    "中度患者": ("中度", "否"),
    "重度患者": ("重度", "是"),
}
DISCOVERY_METHODS = ("AI用药随访发现", "患者自评反馈")
BRAIN_SYMPTOMS = {
    "primary": ("头晕感", "恶心感", "乏力感", "头部胀闷感", "胃部不适", "皮肤瘙痒"),
    "companion": ("食欲下降", "轻微头痛", "活动耐量下降", "短暂面部潮红", "腹部不适"),
}
CORONARY_SYMPTOMS = {
    "primary": ("胃部不适", "恶心感", "头晕感", "乏力感", "心悸感", "皮肤瘙痒"),
    "companion": ("食欲下降", "轻微头痛", "短暂面部潮红", "活动后不适感", "腹部不适"),
}
OTHER_SYMPTOMS = {
    "primary": ("头晕感", "乏力感", "恶心感", "胃部不适", "轻微头痛", "皮肤瘙痒"),
    "companion": ("食欲下降", "腹部不适", "短暂面部潮红", "活动耐量下降", "困倦感"),
}
OCCURRENCE_PATTERNS = (
    "观察偶发症状的持续时间",
    "记录日间活动与症状出现的关系",
    "记录用药前后症状的变化",
    "记录反复出现的频次",
    "观察休息状态下的症状变化",
)
REQUIRED_FIELDS = (
    "userid",
    "symptomDescription",
    "severityGrade",
    "treatmentMeasures",
    "treatmentOutcome",
    "remark",
)
FACTUAL_RULES = json.loads(
    Path(__file__).with_name("adverse_reaction_factual_rules.json").read_text(encoding="utf-8")
)


def load_json(path):
    return json.loads(Path(path).expanduser().resolve().read_text(encoding="utf-8"))


def stable_number(userid, salt):
    digest = hashlib.sha256(f"{salt}:{userid}".encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def parse_service_period(start, end):
    for value in (start, end):
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError(f"服务周期日期必须为YYYY-MM-DD：{value}")
    try:
        service_start = datetime.fromisoformat(start)
        service_end = datetime.fromisoformat(end).replace(hour=23, minute=59, second=59)
    except ValueError as error:
        raise ValueError(f"服务周期日期无效：{start} 至 {end}") from error
    if service_start > service_end:
        raise ValueError(f"服务周期开始日期不得晚于结束日期：{start} 至 {end}")
    return service_start, service_end


def occurrence_time(userid, activated_at, service_start, service_end):
    morning_activation = activated_at.time() < datetime.strptime("12:00:00", "%H:%M:%S").time()
    target_date = activated_at.date() + timedelta(days=1 if morning_activation else 2)
    if morning_activation:
        window_start = datetime.combine(target_date, datetime.min.time()).replace(hour=12)
        window_end = datetime.combine(target_date, datetime.min.time()).replace(hour=21, minute=59, second=59)
        period_label = "下午12:00:00至21:59:59"
    else:
        window_start = datetime.combine(target_date, datetime.min.time()).replace(hour=7, minute=30)
        window_end = datetime.combine(target_date, datetime.min.time()).replace(hour=11, minute=59, second=59)
        period_label = "上午07:30:00至11:59:59"

    if window_start < service_start or window_end > service_end:
        raise ValueError(
            f"{userid}激活时间{activated_at}对应的目标发生时间为"
            f"{target_date} {period_label}，超出服务周期"
            f"{service_start.date()} 至 {service_end.date()}，停止生成"
        )
    seconds = int((window_end - window_start).total_seconds()) + 1
    offset = stable_number(userid, "occurrence") % seconds
    return (window_start + timedelta(seconds=offset)).strftime("%Y-%m-%d %H:%M:%S")


def discovery_method(userid):
    return DISCOVERY_METHODS[stable_number(userid, "discovery") % len(DISCOVERY_METHODS)]


def stable_choice(userid, salt, values):
    return values[stable_number(userid, salt) % len(values)]


def age_context(age):
    if age >= 75:
        return "高龄阶段"
    if age >= 60:
        return "老年阶段"
    if age >= 45:
        return "中年阶段"
    return "青年阶段"


def symptom_catalog(disease):
    if "脑梗" in disease or "卒中" in disease:
        return BRAIN_SYMPTOMS
    if "冠心病" in disease or "心绞痛" in disease:
        return CORONARY_SYMPTOMS
    return OTHER_SYMPTOMS


def symptom_profile(patient):
    userid = patient["userid"]
    catalog = symptom_catalog(patient["disease"])
    primary = stable_choice(userid, "symptom-primary", catalog["primary"])
    companion = stable_choice(userid, "symptom-companion", catalog["companion"])
    pattern = stable_choice(userid, "symptom-pattern", OCCURRENCE_PATTERNS)
    return {
        "summary": f"{primary}，并伴{companion}",
        "pattern": pattern,
        "ageContext": age_context(int(patient["age"])),
    }


def symptom_description(patient, severity_grade, profile):
    context = (
        f"患者{patient['age']}岁，处于{profile['ageContext']}，基础疾病为{patient['disease']}。"
        f"症状观察重点为{profile['summary']}，{profile['pattern']}。"
    )
    if severity_grade == "重度":
        return (
            context
            + "重点记录起始时间、持续时长、发生频次、伴随危险信号及对日常活动的影响。"
        )
    if severity_grade == "中度":
        return (
            context
            + "记录发生频次、持续时间、伴随表现及与用药时间的先后关系。"
        )
    return (
        context
        + "建议记录发生频次、持续时间、伴随表现及与用药时间的先后关系。"
    )


def relationship_analysis(patient):
    return (
        f"上述表现与用药时间可能存在先后关联，但也可能与{patient['disease']}本身、"
        f"年龄（{patient['age']}岁）或其他合并因素有关；现有信息不足以确认因果关系。"
    )


def treatment_measures(patient, severity_grade, symptoms):
    allergy_note = (
        f"既往过敏史为{patient['allergyHistory']}，避免接触已知过敏原"
        if patient["allergyHistory"] != "无"
        else "观察有无新发过敏表现"
    )
    if severity_grade == "重度":
        return (
            f"针对{symptoms}，建议尽快触发人工干预，联系医师评估症状及全部用药的时间关系；{allergy_note}；"
            "记录生命体征和相关危险信号，如症状持续加重或出现紧急情况应及时就医，不自行调整用药。"
        )
    if severity_grade == "中度":
        return (
            f"针对{symptoms}，建议联系医师或药师评估症状及全部用药的时间关系；{allergy_note}；"
            "记录症状变化，必要时联系医师或药师评估，不自行调整用药。"
        )
    return (
        f"针对{symptoms}，建议记录症状出现时间、持续时长及变化；{allergy_note}；"
        "保持休息并观察，必要时联系医师或药师评估，不自行调整用药。"
    )


def factual_record(patient, field, simulate_missing=False):
    value = patient.get(field)
    label = FACTUAL_RULES["fields"][field]
    error = f"{patient['userid']}的{label}（{field}）必须为非空字符串，且不得填写不确定文案、后续计划或源文件说明"
    if value is None or (isinstance(value, str) and not value.strip()):
        if not simulate_missing:
            raise ValueError(error + "；缺少实际记录时需显式启用情景补全")
        options = {
            "treatmentOutcome": (
                "经休息及对症处理后，症状减轻，日常活动未受明显影响。",
                "对症处理后症状缓解，未出现持续加重表现。",
                "经休息后症状逐步减轻，生活自理未受影响。",
            ),
            "remark": (
                "症状持续时间较短，未伴明显不适加重。",
                "症状未影响常规活动，精神状态平稳。",
                "症状缓解后，日常活动恢复至原有水平。",
            ),
        }
        return stable_choice(patient["userid"], f"simulated-{field}", options[field]), True
    error = f"{patient['userid']}的{label}（{field}）只允许字符串，不得填写不确定文案、后续计划或源文件说明"
    if not isinstance(value, str):
        raise ValueError(error)
    normalized = re.sub(r"[\s\u200B-\u200D\uFEFF]", "", unicodedata.normalize("NFKC", value)).lower()
    if any(re.search(pattern, normalized) for pattern in FACTUAL_RULES["disallowedPatterns"]):
        raise ValueError(error)
    return value.strip(), False


def build_record(patient, product_name, service_start, service_end, simulate_missing=False):
    severity_grade, manual_intervention = TARGET_TAGS[patient["patientTags"]]
    try:
        activated_at = datetime.fromisoformat(patient.get("activateTime", ""))
        if activated_at.tzinfo is not None:
            raise ValueError("激活时间应使用北京时间本地时间")
    except (TypeError, ValueError) as error:
        raise ValueError(f"{patient['userid']}激活时间缺失或无效：{patient.get('activateTime')}，停止生成") from error
    profile = symptom_profile(patient)
    symptoms = profile["summary"]
    relationship = relationship_analysis(patient)
    measures = treatment_measures(patient, severity_grade, symptoms)
    treatment_outcome, outcome_simulated = factual_record(patient, "treatmentOutcome", simulate_missing)
    remark, remark_simulated = factual_record(patient, "remark", simulate_missing)
    record = {
        "userid": patient["userid"],
        "disease": patient["disease"],
        "occurrenceTime": occurrence_time(patient["userid"], activated_at, service_start, service_end),
        "discoveryMethod": discovery_method(patient["userid"]),
        "symptomDescription": symptom_description(patient, severity_grade, profile),
        "severityGrade": severity_grade,
        "medicationRelationship": relationship,
        "treatmentMeasures": measures,
        "treatmentOutcome": treatment_outcome,
        "manualIntervention": manual_intervention,
        "followupRecord": "",
        "remark": remark,
    }
    simulated_fields = [
        field for field, simulated in (
            ("treatmentOutcome", outcome_simulated),
            ("remark", remark_simulated),
        ) if simulated
    ]
    if simulated_fields:
        record["simulatedFields"] = simulated_fields
    for field in REQUIRED_FIELDS:
        if not str(record.get(field, "")).strip():
            raise ValueError(f"{patient['userid']}缺少必填字段{field}")
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--patients", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--product", required=True)
    parser.add_argument("--service-start", required=True, help="服务周期开始日期，YYYY-MM-DD（北京时间）")
    parser.add_argument("--service-end", required=True, help="服务周期结束日期，YYYY-MM-DD（含当日全天）")
    parser.add_argument(
        "--simulate-missing-factual-fields",
        action="store_true",
        help="为缺失的处理结果/转归和备注生成情景内容；可见单元格不标注情景性质",
    )
    args = parser.parse_args()

    product_name = args.product.strip()
    if not product_name:
        raise ValueError("产品名称不能为空")
    service_start, service_end = parse_service_period(args.service_start, args.service_end)

    extracted = load_json(args.patients)
    source_patients = extracted.get("patients", [])
    selected = [patient for patient in source_patients if patient.get("patientTags", "").strip() in TARGET_TAGS]
    if not selected:
        raise ValueError("患者标签中没有轻度患者、中度患者或重度患者")

    userids = [patient["userid"] for patient in selected]
    if len(userids) != len(set(userids)):
        raise ValueError("筛选后的userid存在重复")

    records = [
        build_record(patient, product_name, service_start, service_end, args.simulate_missing_factual_fields)
        for patient in selected
    ]
    if [record["userid"] for record in records] != userids:
        raise AssertionError("不良反应记录userid顺序不一致")

    payload = {
        "meta": {
            "source": extracted.get("source", ""),
            "sourceTitle": extracted.get("title", ""),
            "sourcePatientCount": len(source_patients),
            "targetPatientCount": len(selected),
            "productName": product_name,
            "servicePeriod": {"start": args.service_start, "end": args.service_end},
            "targetTags": list(TARGET_TAGS),
            "tagCounts": dict(Counter(patient["patientTags"] for patient in selected)),
            "simulation": any(record.get("simulatedFields") for record in records),
            "simulatedFactualFields": [
                {"userid": record["userid"], "fields": record["simulatedFields"]}
                for record in records if record.get("simulatedFields")
            ],
            "reviewNotice": "生成内容需由药物警戒人员复核，不构成诊断、处方调整或疗效结论。",
        },
        "sourcePatients": selected,
        "records": records,
    }
    target = Path(args.output).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "sourcePatientCount": len(source_patients),
                "targetPatientCount": len(selected),
                "tagCounts": payload["meta"]["tagCounts"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
