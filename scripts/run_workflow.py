"""Run a document workflow in a fresh private directory; return only verified outputs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


SCRIPTS = Path(__file__).resolve().parent
ASSETS = SCRIPTS.parent / "assets"


def run(script, *args):
    binary = sys.executable if script.endswith(".py") else os.environ.get("NODE_BINARY") or "node"
    return subprocess.run([binary, SCRIPTS / script, *args], check=True, text=True,
                          stdout=subprocess.PIPE, env={**os.environ, "PYTHON_BINARY": sys.executable}).stdout.strip()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def label(value):
    value = value.strip().replace("/", "／").replace("\\", "＼")
    if not value:
        raise ValueError("产品名称不能为空")
    return value


def adverse(args, work):
    patients, payload = work / "patients.json", work / "adverse.json"
    run("extract_patients.py", "--source", args.source, "--output", patients)
    options = [] if args.actual else ["--simulate-missing-factual-fields"]
    run("generate_adverse_reactions.py", "--patients", patients, "--product", args.product,
        "--service-start", args.start, "--service-end", args.end, "--output", payload, *options)
    meta = read(payload)["meta"]
    suffix = "" if args.actual else "_模拟"
    path = work / f"不良反应清单_{label(args.product)}_{args.start[:7]}{suffix}.xlsx"
    report = work / "verification.json"
    run("build_adverse_reaction_workbook.mjs", "--payload", payload, "--template",
        ASSETS / "adverse-reaction-template.xlsx", "--output", path, "--preview-dir", work)
    run("verify_adverse_reaction_workbook.mjs", "--payload", payload, "--workbook", path, "--report", report)
    qc = read(report)
    images = [work / f"adverse-{part}.png" for part in ("first", "middle", "last")]
    if (qc["status"] != "passed" or qc["rowCount"] != meta["targetPatientCount"] or not qc["exactUseridOrderMatch"]
            or not all(p.is_file() and p.stat().st_size for p in images)):
        raise ValueError("不良反应人数、顺序或预览校验失败")
    return dict(outputs=[path], verification=report, previews=images, count=qc["rowCount"],
                simulatedCount=len(meta["simulatedFactualFields"]))


def report_request(args, work):
    parsed = work / "request.json"
    run("parse_report_request.mjs", "--input", args.input, "--output", parsed)
    request = read(parsed)
    if request["workflow"] == "interview":
        from interview_documents import prepare_content
        source = work / "interview-sources.json"
        run("prepare_interview_sources.py", "--request", parsed, "--output", source)
        return prepare_content(read(source), work, args.product or request.get("product"))
    period = request["period"]
    insight = work / "insight.json"
    sources = [arg for path in request["sourcePaths"] for arg in ("--source", path)]
    options = [arg for key in ("client", "provider") if request.get(key) for arg in ("--" + key, request[key])]
    run("extract_insight_sources.py", *sources, "--product", request["product"], "--start", period["start"],
        "--end", period["end"], *options, "--output", insight)
    manifest = run("generate_insight_charts.py", "--insight", insight, "--output-dir", work / "charts")
    output = work / f"患者洞察报告_{label(request['product'])}_{period['start'][:7]}.docx"
    template = ["--template", request["templatePath"]] if request.get("templatePath") else []
    run("build_insight_report.py", "--insight", insight, "--charts", manifest, *template, "--output", output)
    qc = run("validate_insight_report.py", "--insight", insight, "--docx", output)
    if not json.loads(qc)["valid"] or not output.is_file():
        raise ValueError("洞察报告校验失败")
    verification = work / "verification.json"
    verification.write_text(qc, encoding="utf-8")
    return dict(outputs=[output], verification=verification, count=read(insight)["metadata"]["patientCount"],
                visualReview="pending")


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="workflow", required=True)
    ae = commands.add_parser("adverse")
    for key in ("source", "product", "start", "end"):
        ae.add_argument("--" + key, required=True)
    ae.add_argument("--actual", action="store_true", help="禁止情景补全")
    report = commands.add_parser("report")
    report.add_argument("--input", required=True)
    report.add_argument("--product")
    interview = commands.add_parser("interview")
    interview.add_argument("--content", type=Path, required=True)
    for sub in (ae, report, interview):
        sub.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=args.workflow + "-", dir=args.work_dir.resolve()))
    if args.workflow == "interview":
        from interview_documents import build_documents
        result = build_documents(args.content.resolve(), work)
    else:
        result = (adverse if args.workflow == "adverse" else report_request)(args, work)
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
