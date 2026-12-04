import fs from "node:fs/promises";
import path from "node:path";
import { loadWorkbookTools } from "./workbook_runtime.mjs";
import { validateAdverseReactionWording } from "./adverse_reaction_wording.mjs";

const { FileBlob, SpreadsheetFile, backend } = await loadWorkbookTools();

const HEADERS = [
  "序号", "患者ID", "疾病", "不良反应发生时间", "不良反应症状描述",
  "不良反应严重程度分级", "与用药关系分析", "处理措施", "处理结果/转归",
  "是否触发人工干预", "备注",
];

function parseArgs(argv) {
  const result = {};
  for (let index = 0; index < argv.length; index += 2) {
    if (!argv[index]?.startsWith("--") || argv[index + 1] === undefined) throw new Error(`参数错误：${argv[index] ?? ""}`);
    result[argv[index].slice(2)] = argv[index + 1];
  }
  return result;
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function parseDateTime(value, label = "日期时间") {
  const normalized = String(value).replace(" ", "T");
  assert(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(normalized), `${label}无效：${value}`);
  const parsed = new Date(normalized + "+08:00");
  assert(!Number.isNaN(parsed.getTime()), `${label}无效：${value}`);
  assert(new Date(parsed.getTime() + 8 * 3600000).toISOString().slice(0, 19) === normalized, `${label}无效：${value}`);
  return parsed;
}

function parseServicePeriod(period) {
  assert(/^\d{4}-\d{2}-\d{2}$/.test(period?.start) && /^\d{4}-\d{2}-\d{2}$/.test(period?.end), "服务周期缺失或格式无效，必须为YYYY-MM-DD");
  const start = parseDateTime(`${period.start} 00:00:00`, "服务周期开始日期");
  const end = parseDateTime(`${period.end} 23:59:59`, "服务周期结束日期");
  assert(start <= end, "服务周期开始日期不得晚于结束日期");
  return { start, end };
}

function isWithinDailyOccurrenceWindow(value) {
  const hours = (value.getUTCHours() + 8) % 24;
  const minutes = value.getUTCMinutes();
  const seconds = value.getUTCSeconds();
  const total = hours * 3600 + minutes * 60 + seconds;
  return total >= 7 * 3600 + 30 * 60 && total <= 21 * 3600 + 59 * 60 + 59;
}

function beijingParts(value) {
  const shifted = new Date(value.getTime() + 8 * 3600000);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    totalSeconds: shifted.getUTCHours() * 3600 + shifted.getUTCMinutes() * 60 + shifted.getUTCSeconds(),
  };
}

function beijingDateTime(year, month, day, hour, minute, second) {
  return new Date(Date.UTC(year, month - 1, day, hour, minute, second) - 8 * 3600000);
}

function beijingDateKey(value) {
  const parts = beijingParts(value);
  return `${parts.year}-${String(parts.month).padStart(2, "0")}-${String(parts.day).padStart(2, "0")}`;
}

function expectedOccurrenceWindow(activation) {
  const parts = beijingParts(activation);
  const morningActivation = parts.totalSeconds < 12 * 3600;
  const shiftedTarget = new Date(Date.UTC(parts.year, parts.month - 1, parts.day + (morningActivation ? 1 : 2)));
  const year = shiftedTarget.getUTCFullYear();
  const month = shiftedTarget.getUTCMonth() + 1;
  const day = shiftedTarget.getUTCDate();
  if (morningActivation) {
    return {
      start: beijingDateTime(year, month, day, 12, 0, 0),
      end: beijingDateTime(year, month, day, 21, 59, 59),
      label: "目标下午时段12:00:00至21:59:59",
    };
  }
  return {
    start: beijingDateTime(year, month, day, 7, 30, 0),
    end: beijingDateTime(year, month, day, 11, 59, 59),
    label: "目标上午时段07:30:00至11:59:59",
  };
}

function validateOccurrenceTime(userid, occurrence, activation, servicePeriod) {
  assert(occurrence > activation, `${userid}发生时间未晚于激活时间`);
  assert(occurrence >= servicePeriod.start && occurrence <= servicePeriod.end, `${userid}发生时间不在服务周期内`);
  const expected = expectedOccurrenceWindow(activation);
  assert(
    expected.start >= servicePeriod.start && expected.end <= servicePeriod.end,
    `${userid}激活时间对应的目标时段超出服务周期`,
  );
  assert(
    beijingDateKey(occurrence) === beijingDateKey(expected.start),
    `${userid}发生时间不在激活时间对应的目标日期${beijingDateKey(expected.start)}`,
  );
  assert(occurrence >= expected.start && occurrence <= expected.end, `${userid}发生时间不在${expected.label}`);
  assert(isWithinDailyOccurrenceWindow(occurrence), `${userid}发生时间不在每日07:30至21:59:59窗口内`);
}

const args = parseArgs(process.argv.slice(2));
for (const key of ["payload", "workbook", "report"]) {
  if (!args[key]) throw new Error(`缺少--${key}`);
}
const payload = JSON.parse(await fs.readFile(path.resolve(args.payload), "utf8"));
const workbookPath = path.resolve(args.workbook);
const reportPath = path.resolve(args.report);
const records = payload.records ?? [];
const sourcePatients = payload.sourcePatients ?? [];
const productName = String(payload.meta?.productName ?? "").trim();
const servicePeriod = parseServicePeriod(payload.meta?.servicePeriod);
assert(!payload.meta?.simulation || path.basename(workbookPath).includes("模拟"), "含情景补全内容的文件名必须标记“模拟”");
const expectedUserids = records.map((record) => record.userid);
const patientByUserid = new Map(sourcePatients.map((patient) => [patient.userid, patient]));

const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(workbookPath));
const sheet = workbook.worksheets.getItemAt(0);
const values = sheet.getUsedRange(true).values;
assert(productName, "产品名称不能为空");
assert(
  !values.flat().some((value) => typeof value === "string" && /模拟|虚构|情景生成|示例/.test(value)),
  "工作簿单元格不得标注情景生成性质",
);
assert(String(values[0]?.[0] ?? "") === "不良反应（AE）记录清单", "不良反应清单标题不符合要求");
assert(values.length === records.length + 2, `不良反应清单行数错误：${values.length}`);
const headers = values[1].map((value) => String(value ?? "").trim());
assert(JSON.stringify(headers) === JSON.stringify(HEADERS), "不良反应清单表头不匹配");
const rows = values.slice(2);
const actualUserids = rows.map((row) => String(row[1] ?? ""));
assert(JSON.stringify(actualUserids) === JSON.stringify(expectedUserids), "userid集合或顺序与payload不一致");
assert(new Set(actualUserids).size === actualUserids.length, "不良反应清单userid存在重复");

for (let index = 0; index < rows.length; index += 1) {
  const row = rows[index];
  const record = records[index];
  const patient = patientByUserid.get(record.userid);
  assert(Number(row[0]) === index + 1, `${record.userid}序号错误`);
  assert(String(row[2] ?? "") === record.disease, `${record.userid}疾病不一致`);
  assert(["轻度", "中度", "重度"].includes(String(row[5] ?? "")), `${record.userid}严重程度不符合枚举`);
  assert(
    (row[5] === "重度" && row[9] === "是")
      || (row[5] === "中度" && row[9] === "否")
      || (row[5] === "轻度" && row[9] === "否"),
    `${record.userid}严重程度与人工干预映射错误`,
  );
  assert(patient, `${record.userid}缺少源患者`);
  assert(String(row[3] ?? "") === record.occurrenceTime, `${record.userid}发生时间与payload不一致`);
  const occurrence = parseDateTime(row[3]);
  const activation = parseDateTime(patient.activateTime, `${record.userid}激活时间`);
  validateOccurrenceTime(record.userid, occurrence, activation, servicePeriod);
  assert(String(row[4] ?? "") === record.symptomDescription, `${record.userid}症状描述与payload不一致`);
  assert(String(row[6] ?? "") === record.medicationRelationship, `${record.userid}关系分析与payload不一致`);
  assert(String(row[7] ?? "") === record.treatmentMeasures, `${record.userid}处理措施与payload不一致`);
  assert(String(row[8] ?? "") === record.treatmentOutcome, `${record.userid}转归与payload不一致`);
  assert(String(row[10] ?? "") === record.remark, `${record.userid}备注与payload不一致`);
  assert(!String(row[4] ?? "").includes(productName), `${record.userid}症状描述不得包含当前产品名称`);
  validateAdverseReactionWording({
    userid: record.userid,
    severityGrade: String(row[5] ?? ""),
    symptomDescription: String(row[4] ?? ""),
    medicationRelationship: String(row[6] ?? ""),
    treatmentMeasures: String(row[7] ?? ""),
    treatmentOutcome: String(row[8] ?? ""),
    remark: String(row[10] ?? ""),
  }, productName);
  assert(!String(row[4] ?? "").includes("草案"), `${record.userid}症状描述包含草案标签`);
  assert(!String(row[10] ?? "").includes("草案"), `${record.userid}备注包含草案标签`);
}
assert(sheet.tables.items.length === 1, "不良反应清单必须且只能包含一个表格对象");

const first = await workbook.inspect({ kind: "region", sheetId: sheet.name, range: `A1:K${Math.min(rows.length + 2, 7)}`, maxChars: 6000 });
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A",
  options: { useRegex: true, maxResults: 100 },
  summary: "final adverse reaction formula error scan",
});
assert(errors.ndjson.includes("matched 0 entries"), "不良反应清单存在公式错误");

const report = {
  status: "passed",
  backend,
  rowCount: rows.length,
  distinctUseridCount: new Set(actualUserids).size,
  exactUseridOrderMatch: true,
  validSeverityAndInterventionMapping: true,
  occurrenceTimesFollowActivation: true,
  occurrenceTimesWithinServicePeriod: true,
  occurrenceTimesWithinDailyWindow: true,
  occurrenceTimesMatchActivationPeriodRule: true,
  servicePeriod: payload.meta.servicePeriod,
  productName,
  productAwareContent: true,
  symptomDescriptionsExcludeProductName: true,
  mildNarrativesExcludeManualVerificationWording: true,
  medicationRelationshipsExcludePromotedProduct: true,
  narrativesExcludePendingVerificationWording: true,
  simulatedContentMarkedInFilename: payload.meta?.simulation ? path.basename(workbookPath).includes("模拟") : null,
  noDraftPrefixes: true,
  tableObjects: sheet.tables.items.length,
  formulaErrors: "matched 0 entries",
  inspectedFirstRange: first.ndjson,
};
await fs.mkdir(path.dirname(reportPath), { recursive: true });
await fs.writeFile(reportPath, JSON.stringify(report, null, 2), "utf8");
console.log(JSON.stringify({
  status: report.status,
  rowCount: report.rowCount,
  distinctUseridCount: report.distinctUseridCount,
  exactUseridOrderMatch: report.exactUseridOrderMatch,
  formulaErrors: report.formulaErrors,
}));
