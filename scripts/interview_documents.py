"""Clone interview templates from structured, source-linked answers and verify saved documents."""
from collections import Counter
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree as xml


ASSETS = Path(__file__).resolve().parents[1] / "assets"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PART = "word/document.xml"
HEADER_FOOTER = re.compile(r"word/(?:header|footer)[^/]*\.xml")
FONT_NAME = "宋体"
FONT_SLOTS = ("ascii", "hAnsi", "eastAsia", "cs")
THEME_SLOTS = ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme", "csTheme")
TITLES = {"records": "患者访谈记录明细", "analysis": "患者访谈分析报告"}


def save(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare_content(source, work, product):
    if source["dialogueMode"] != "simulated":
        return dict(mode=source["dialogueMode"], source=work / "interview-sources.json",
                    action="按访谈契约处理真实原文或提纲，禁止模拟补全")
    records = []
    for p in source["selectedPatients"]:
        if not p["patientName"]:
            raise ValueError(f"{p['userid']} 缺少姓名")
        records.append(dict(userid=p["userid"], date="", summary="", rounds=[dict(question="", answer="") for _ in range(7)]))
    content = dict(product=product or "", records=records)
    if "analysis" in source["outputKinds"]:
        content.update(findings=[dict(title="", observation="", analysis="", references=[]) for _ in range(3)],
                       suggestions=[""])
    target = work / "content.json"
    save(target, content)
    return dict(content=target, source=work / "interview-sources.json", count=len(records),
                action="AI依据本批资料完成问答；深度访谈每个主题引用references=[{userid,round}]，轮次从1开始。无需再次确认，立即执行interview。")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def field(obj, key):
    value = obj.get(key)
    require(isinstance(value, str) and value.strip(), f"访谈内容缺失：{key}")
    return value.strip()


def validate_content(source, content):
    require(source["dialogueMode"] == "simulated" and source["simulationAuthorized"], "禁止对真实访谈或提纲使用情景构建器")
    patients = source["selectedPatients"]
    records = content["records"]
    require([r["userid"] for r in records] == [p["userid"] for p in patients], "访谈名单或顺序与本次入选名单不符")
    by_id = {}
    for patient, row in zip(patients, records):
        day = date.fromisoformat(field(row, "date")).isoformat()
        require(source["period"]["start"] <= day <= source["period"]["end"], "访谈日期超出本次周期")
        field(row, "summary")
        require(row["rounds"], "缺少访谈问答")
        for pair in row["rounds"]:
            field(pair, "question")
            field(pair, "answer")
        by_id[row["userid"]] = (patient["patientName"], row["rounds"])
    if "analysis" not in source["outputKinds"]:
        return []
    require(3 <= len(content["findings"]) <= 5, "深度访谈需要3至5个主题")
    require(content["suggestions"] and all(isinstance(s, str) and s.strip() for s in content["suggestions"]), "缺少建议或无")
    themes = []
    for item in content["findings"]:
        for key in ("title", "observation", "analysis"):
            field(item, key)
        quotes, ids = [], set()
        for ref in item["references"]:
            uid, number = ref["userid"], ref["round"]
            require(uid in by_id and type(number) is int and 1 <= number <= len(by_id[uid][1]), "引语定位失败")
            name, rounds = by_id[uid]
            ids.add(uid)
            quotes.append(f'“{field(rounds[number-1], "answer")}” （{name}，Q{number}）')
        require(quotes, "每个主题必须有本次明细引语")
        themes.append((item, len(ids), quotes))
    return themes


def text(node):
    return "".join(t.text or "" for t in node.iter(W + "t"))


def body(archive):
    return xml.fromstring(archive.read(PART)).find(W + "body")


def font_properties(root):
    for run in root.iter(W + "r"):
        props = run.find(W + "rPr")
        if props is None:
            props = xml.Element(W + "rPr")
            run.insert(0, props)
        yield props
    yield from root.iterfind(".//" + W + "pPr/" + W + "rPr")


def is_songti(fonts):
    return fonts is not None and all(fonts.get(W + slot) == FONT_NAME for slot in FONT_SLOTS) and \
        not any(W + slot in fonts.attrib for slot in THEME_SLOTS)


def apply_songti(root):
    changed = False
    for props in font_properties(root):
        fonts = props.find(W + "rFonts")
        if is_songti(fonts):
            continue
        if fonts is None:
            fonts = xml.Element(W + "rFonts")
            props.insert(1 if props.find(W + "rStyle") is not None else 0, fonts)
        for slot in THEME_SLOTS:
            fonts.attrib.pop(W + slot, None)
        for slot in FONT_SLOTS:
            fonts.set(W + slot, FONT_NAME)
        changed = True
    return changed


def serialize(root):
    return xml.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def songti_story(data):
    root = xml.fromstring(data)
    return serialize(root) if apply_songti(root) else data


def templates(paths, kinds):
    if not paths:
        return {kind: ASSETS / f"patient-interview-{kind}-template.docx" for kind in kinds}
    result = {}
    for path in paths:
        with ZipFile(Path(path).expanduser()) as archive:
            title = text(body(archive).find(W + "p"))
        for kind in kinds:
            if TITLES[kind] in title:
                require(kind not in result, "重复模板角色")
                result[kind] = Path(path).expanduser()
    require(set(result) == set(kinds), "自定义模板角色不匹配，请按模板契约检查")
    return result


def fill(node, *values):
    # Keep separate heading and body runs so size, bold and other formatting survive.
    runs = [r for r in node.iter(W + "r") if r.find(W + "t") is not None]
    require(runs, "模板节点缺少文本样式")
    while len(runs) < len(values):
        extra = deepcopy(runs[-1])
        runs[-1].addnext(extra)
        runs.append(extra)
    for i, run in enumerate(runs):
        nodes = run.findall(W + "t")
        nodes[0].text = str(values[i]) if i < len(values) else ""
        for extra in nodes[1:]:
            run.remove(extra)
    return node


def table_row(prototype, values):
    row = deepcopy(prototype)
    cells = row.findall(W + "tc")
    require(len(cells) == len(values), "模板表格列数不符")
    for cell, value in zip(cells, values):
        fill(cell, value)
    props = row.find(W + "trPr")
    if props is None:
        props = xml.Element(W + "trPr")
        row.insert(0, props)
    if props.find(W + "cantSplit") is None:
        xml.SubElement(props, W + "cantSplit")
    return row


def demographics(person):
    evidence = person["evidence"]
    master = evidence["patients"][0]
    meds = list(dict.fromkeys(str(row["联合用药"]) for row in evidence.get("medicationReminders", []) if row.get("联合用药")))
    return [person["patientName"], f'{master.get("性别") or ""}/{master.get("年龄") or ""}岁',
            master.get("疾病") or "", master.get("地区") or master.get("所属地区") or "",
            "；".join(meds) or "无登记", str(len(evidence["followups"])), str(len(evidence["symptomAssessments"]))]


def compose(root, kind, source, content, themes):
    ps, tables = root.findall(W + "p"), root.findall(W + "tbl")
    section = root.find(W + "sectPr")
    for node in list(root):
        root.remove(node)
    people = source["selectedPatients"]
    method = source["researchMethod"]
    detail = kind == "records"
    count = len(people)
    stats = Counter(p["severity"] for p in people)
    summary = "、".join(f"{s}{n}人" for s, n in stats.items())
    title = ("" if detail else content["product"]) + TITLES[kind]
    root.append(fill(ps[0], title))
    root.append(fill(ps[1], f'调研时间：{source["researchTime"]}    调研方式：{method}    调研数量：{count}人'))
    root.append(fill(ps[2], "一、调研对象概述" if detail else "一、调研概述"))
    root.append(fill(ps[3], f"本次调研访谈{count}位患者，不良反应分级为{summary}。采用{method}了解患者的日常体验和随访需求。"))
    overview = tables[0]
    header, prototype, *rest = overview.findall(W + "tr")
    for row in [prototype, *rest]:
        overview.remove(row)
    fill(header.findall(W + "tc")[5 if detail else 4], "登记用药")
    for i, person in enumerate(people, 1):
        values = demographics(person)
        overview.append(table_row(prototype, [str(i)] + (values if detail else values[:3] + [values[4]])))
    root.append(overview)
    if detail:
        for i, (person, record) in enumerate(zip(people, content["records"])):
            page = deepcopy(ps[4])
            for child in list(page):
                if child.tag != W + "pPr":
                    page.remove(child)
            xml.SubElement(xml.SubElement(page, W + "r"), W + "br", {W + "type": "page"})
            root.append(page)
            if not i:
                root.append(fill(ps[5], "二、访谈记录"))
            table = deepcopy(tables[1])
            rows = table.findall(W + "tr")
            for row in rows:
                table.remove(row)
            name, sex_age, disease, _, meds, *_ = demographics(person)
            table.append(table_row(rows[0], [f"{name} 一对一{method}记录"]))
            for key, value in [("姓名", name), ("患者ID", person["userid"]), ("性别/年龄", sex_age),
                               ("疾病", disease), ("登记用药", meds), ("日期/方式/轮次", f'{record["date"]} / {method} / {len(record["rounds"])}轮')]:
                table.append(table_row(rows[1], [key, value]))
            for j, pair in enumerate(record["rounds"], 1):
                table.append(table_row(rows[5], [f'Q{j}：{field(pair, "question")}', field(pair, "answer")]))
            root.append(table)
            root.append(fill(deepcopy(ps[6]), "核心反馈摘要：", record["summary"]))
    else:
        root.append(fill(ps[7], "二、核心发现"))
        for num, (item, total, quotes) in enumerate(themes, 1):
            root.append(fill(deepcopy(ps[8]), f'（{num}）{item["title"]}'))
            root.append(fill(deepcopy(ps[9]), "1. 现象描述：", item["observation"]))
            root.append(fill(deepcopy(ps[10]), "2. 数据支撑：", f"本主题涉及{total}位受访者，共{len(quotes)}条回答。"))
            root.append(fill(deepcopy(ps[11]), "3. 原话引用："))
            for quote in quotes:
                root.append(fill(deepcopy(ps[12]), quote))
            root.append(fill(deepcopy(ps[13]), "4. 分析：", item["analysis"]))
        index = next(i for i, p in enumerate(ps) if "三、改进建议" in text(p))
        root.append(ps[index])
        for suggestion in content["suggestions"]:
            root.append(fill(deepcopy(ps[index+1]), suggestion))
    root.append(section)


def verify(template, target, kind, source, content, themes):
    with ZipFile(template) as original, ZipFile(target) as saved:
        require(original.namelist() == saved.namelist(), "模板包部件清单变动")
        for part in original.namelist():
            if part == PART:
                continue
            data = original.read(part)
            expected = songti_story(data) if HEADER_FOOTER.fullmatch(part) else data
            require(saved.read(part) == expected, f"模板包部件意外变动：{part}")
        for part in saved.namelist():
            if part == PART or HEADER_FOOTER.fullmatch(part):
                story = xml.fromstring(saved.read(part))
                require(all(is_songti(props.find(W + "rFonts")) for props in font_properties(story)),
                        f"访谈字体未统一为宋体：{part}")
        doc = body(saved)
        base = body(original)
        require(xml.tostring(doc.find(W + "sectPr")) == xml.tostring(base.find(W + "sectPr")), "节属性变动")
    tables = doc.findall(W + "tbl")
    patients = source["selectedPatients"]
    detail = kind == "records"
    require(len(tables) == (1 + len(patients) if detail else 1), "访谈表格数量错误")
    rows = tables[0].findall(W + "tr")
    require(len(rows) == len(patients)+1 and [text(c) for c in rows[0].findall(W+"tc")][:2] == ["序号", "姓名"], "概况表不符")
    for idx, patient in enumerate(patients, 1):
        cells = rows[idx].findall(W + "tc")
        require(len(cells) == (8 if detail else 5) and [text(c) for c in cells[:2]] == [str(idx), patient["patientName"]], "序号或姓名错误")
        if detail:
            lines = [[text(c) for c in row.findall(W+"tc")] for row in tables[idx].findall(W+"tr")]
            require(lines[2] == ["患者ID", patient["userid"]] and lines[1][1] == patient["patientName"], "访谈身份错误")
            expected = [[f'Q{i}：{field(pair, "question")}', field(pair, "answer")] for i, pair in enumerate(content["records"][idx-1]["rounds"], 1)]
            require(lines[7:] == expected, "问答与明细不符")
    if detail:
        require(text(doc.find(W+"p")) == TITLES[kind], "明细主标题错误")
        if source["researchMethod"] == "电话随访":
            require("一对一线上" not in text(doc) and "深度访谈" not in text(doc), "电话随访残留深度访谈文案")
    else:
        paragraphs = [text(p) for p in doc.findall(W+"p")]
        require(all(q in paragraphs for _, _, quotes in themes for q in quotes), "分析报告引语不一致")


def build_documents(path, work):
    source = load(path.parent / "interview-sources.json")
    request = load(path.parent / "request.json")
    content = load(path)
    product = field(content, "product")
    require(not request.get("product") or product == request["product"], "产品名称与请求不符")
    themes = validate_content(source, content)
    selected = templates(request.get("templatePaths", []), source["outputKinds"])
    outputs, hashes = [], {}
    for kind in reversed(source["outputKinds"]):
        template = selected[kind]
        hashes[kind] = sha256(template.read_bytes()).hexdigest()
        safe = product.replace("/", "／").replace("\\", "＼")
        target = work / f'{safe}_{TITLES[kind]}_{source["period"]["start"][:7]}_模拟.docx'
        with ZipFile(template) as original, ZipFile(target, "x") as saved:
            root = body(original)
            compose(root, kind, source, content, themes)
            apply_songti(root)
            document = serialize(root.getroottree())
            for part in original.infolist():
                if part.filename == PART:
                    data = document
                else:
                    data = original.read(part)
                    if HEADER_FOOTER.fullmatch(part.filename):
                        data = songti_story(data)
                saved.writestr(part, data)
        verify(template, target, kind, source, content, themes)
        outputs.insert(0, target)
    report = work / "verification.json"
    save(report, dict(status="passed", mode="simulated", count=len(source["selectedPatients"]),
                      templates=hashes, outputKinds=source["outputKinds"], font=FONT_NAME, visualReview="pending"))
    return dict(outputs=outputs, verification=report, count=len(source["selectedPatients"]), visualReview="pending")
