import fs from "node:fs/promises";
import path from "node:path";
import { loadWorkbookTools } from "./workbook_runtime.mjs";
import { monthlyWorkbookRows } from "./workbook_rows.mjs";

import {
  reminderCombinedMedication,
  sourceMedicationNames,
  validateMedicationPresentation,
  validateCompanyConsumableRules,
  validateMedicationMinimums,
  validateMedicationPlanFields,
  validateSurgeryNames,
  validateSimulationPresentation,
} from "./validate_medication_payload.mjs";
import { validateReminderConfirmation } from "./validate_confirmation_time.mjs";

const { FileBlob, SpreadsheetFile, backend } = await loadWorkbookTools();

function parseArgs(argv) {
  const result = {};
  for (let index = 0; index < argv.length; index += 2) {
    if (!argv[index]?.startsWith("--") || argv[index + 1] === undefined) throw new Error(`参数错误：${argv[index] ?? ""}`);
    result[argv[index].slice(2)] = argv[index + 1];
  }
  return result;
}
const args = parseArgs(process.argv.slice(2));
for (const key of ["payload", "reminder", "medication", "report"]) {
  if (!args[key]) throw new Error(`缺少--${key}`);
}
const payload = JSON.parse(await fs.readFile(path.resolve(args.payload), "utf8"));
validateCompanyConsumableRules(payload);
validateMedicationMinimums(payload);
validateMedicationPlanFields(payload);
validateSurgeryNames(payload);
const patientCount = payload.patients.length;
const expectedUserids = payload.patients.map((patient) => patient.userid);
const expectedProduct = payload.meta.productName;
const reminderPath = path.resolve(args.reminder);
const medicationPath = path.resolve(args.medication);
const reportPath = path.resolve(args.report);

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

const reminderWorkbook = await SpreadsheetFile.importXlsx(await FileBlob.load(reminderPath));
const reminderSheet = reminderWorkbook.worksheets.getItemAt(0);
const reminderValues = reminderSheet.getUsedRange(true).values;
const reminderHeaders = [
  "序号", "患者唯一标识", "姓名", "性别", "年龄", "疾病", "既往过敏史", "用户类型", "来源任务ID", "来源月份",
  "手术名称", "耗材名称", "联合用药", "用药方案确认时间", "用药方案", "用药周期", "方案链接", "本月是否发生不良反应（AE）",
];
assert(JSON.stringify(reminderValues[1]) === JSON.stringify(reminderHeaders), "用药提醒18列表头或来源/手术/耗材列位置错误");
assert(reminderValues.length === patientCount + 2, `用药提醒行数错误：${reminderValues.length}`);
const reminderRows = reminderValues.slice(2);
const reminderUserids = reminderRows.map((row) => String(row[1] ?? ""));
assert(JSON.stringify(reminderUserids) === JSON.stringify(expectedUserids), "用药提醒userid集合或顺序与源数据不一致");
assert(reminderRows.every((row, index) => String(row[7] ?? "") === String(payload.patients[index].userType ?? "") && String(row[8] ?? "") === String(payload.patients[index].sourceTaskId ?? "") && String(row[9] ?? "") === String(payload.patients[index].sourceMonth ?? "")), "用药提醒来源元数据与患者记录不一致");
assert(reminderRows.every((row, index) => String(row[10] ?? "") === payload.records[index].surgeryName), "用药提醒手术名称与生成记录不一致");
assert(reminderRows.every((row) => String(row[11] ?? "") === payload.meta.consumableName), "用药提醒耗材名称与生成记录不一致");
assert(reminderRows.every((row, index) => String(row[12] ?? "") === reminderCombinedMedication(payload.meta, payload.patients[index], payload.records[index])), "用药提醒联合用药与来源或生成记录不一致");
assert(reminderRows.every((row, index) => row[14] === payload.patients[index].medicationPlan), "用药提醒用药方案与生成记录不一致");
assert(reminderRows.every((row, index) => row[15] === payload.patients[index].medicationCycle && String(row[16] ?? "") === "" && row[17] === payload.patients[index].adverseEvent), "用药提醒周期、链接或AE列错位");
if (payload.meta.productType === "用药") {
  if ((payload.meta.combinedMedicationSource ?? "generated") === "generated") {
    assert(reminderRows.every((row) => String(row[12]).split("、")[0] === expectedProduct), "用药提醒联合用药首项缺少当前产品");
  }
  assert(payload.records.every((record) => record.surgeryName === ""), "用药场景surgeryName必须为空");
} else {
  assert(payload.records.every((record) => record.surgeryName), "器械场景surgeryName不能为空");
}
assert(reminderSheet.tables.items.length === 1, "用药提醒必须且只能包含一个表格对象");
for (let index = 0; index < reminderRows.length; index += 1) {
  const patient = payload.patients[index];
  validateReminderConfirmation({
    patient,
    reminderValue: reminderRows[index][13],
    inputFormat: payload.meta.inputFormat,
  });
}

const medicationWorkbook = await SpreadsheetFile.importXlsx(await FileBlob.load(medicationPath));
const medicationSheet = medicationWorkbook.worksheets.getItemAt(0);
const medicationValues = medicationSheet.getUsedRange(true).values;
const medicationHeaders = [
  "序号", "患者唯一标识", "姓名", "用户类型", "来源任务ID", "来源月份",
  "药品名称", "规格", "每次用量", "用药频次", "用药时间", "疗程（天）", "注意事项",
];
assert(JSON.stringify(medicationValues[1]) === JSON.stringify(medicationHeaders), "用药方案13列表头或来源元数据列位置错误");
validateSimulationPresentation(payload, [reminderPath, medicationPath], [
  ...reminderWorkbook.worksheets.items.map(sheet => ({name:sheet.name, values:sheet.getUsedRange(true).values})),
  ...medicationWorkbook.worksheets.items.map(sheet => ({name:sheet.name, values:sheet.getUsedRange(true).values})),
]);
assert(medicationValues.length === payload.medicationItems.length + 2, `用药方案行数错误：${medicationValues.length}`);
const medicationRows = medicationValues.slice(2);
assert(reminderRows.every(row => [14, 15].every(i => String(row[i] ?? "").trim())), "提醒表用药方案或周期为空");
assert(medicationRows.every(row => [7, 8, 9, 10, 11].every(i => String(row[i] ?? "").trim())), "用药方案 H:L 五项给药字段不得为空");
const expectedRows = monthlyWorkbookRows(payload);
const medicationUserids = medicationRows.map((row) => String(row[1] ?? ""));
assert(JSON.stringify([...new Set(medicationUserids)]) === JSON.stringify(expectedUserids), "用药方案userid覆盖或患者顺序与源数据不一致");
assert(medicationRows.every((row) => {
  const patient = payload.patients.find((candidate) => candidate.userid === String(row[1] ?? ""));
  return patient && String(row[3] ?? "") === String(patient.userType ?? "") && String(row[4] ?? "") === String(patient.sourceTaskId ?? "") && String(row[5] ?? "") === String(patient.sourceMonth ?? "");
}), "用药方案来源元数据与患者记录不一致");
assert(medicationRows.every((row, index) => row[6] === payload.medicationItems[index].drugName), "用药方案药物与联合用药顺序不一致");
for (const [index, row] of medicationRows.entries()) {
  validateMedicationPresentation({ userid: row[1], drugName: row[6], medicationTime: row[10], precautions: row[12] });
  assert(row[10] === payload.medicationItems[index].medicationTime, `${row[1]}用药时间与生成记录不一致`);
  assert(row[12] === payload.medicationItems[index].precautions, `${row[1]}注意事项与生成记录不一致`);
}
if (payload.meta.combinedMedicationSource === "关联厂家用药") {
  for (const patient of payload.patients) {
    const savedNames = medicationRows.filter(row => row[1] === patient.userid).map(row => row[6]);
    assert(JSON.stringify(savedNames) === JSON.stringify(sourceMedicationNames(patient)),
      `${patient.userid}实际用药方案与关联厂家用药品种或顺序不一致`);
  }
} else if (payload.meta.productType === "用药") {
  assert(expectedUserids.every((userid) => medicationRows.some((row) => row[1] === userid && row[6] === expectedProduct)), "用药方案有患者缺少当前产品");
}
assert(medicationRows.every((row) => /^每日\d+次$/.test(String(row[9]))), "用药方案频次不是中文定量格式");
assert(medicationRows.every((row) => !/(肌肉注射|肌内注射|静脉滴注|静脉注射|皮下注射|口服)/.test(String(row[10]))), "用药时间包含给药途径");
assert(medicationRows.every((row) => Number.isInteger(row[11]) && row[11] > 0), "疗程天数存在非正整数");
assert(medicationSheet.tables.items.length === 1, "用药方案必须且只能包含一个表格对象");
for (const [name, actual, expected] of [
  ["用药提醒", reminderRows, expectedRows.reminder],
  ["用药方案", medicationRows, expectedRows.medication],
]) {
  for (let index = 0; index < expected.length; index++) {
    assert(actual[index]?.length === expected[index].length, `${name}第${index + 3}行列数错误`);
    assert(actual[index].every((value, column) => (value ?? "") === (expected[index][column] ?? "")),
      `${name}第${index + 3}行字段与payload不一致`);
  }
}

const reminderFirst = await reminderWorkbook.inspect({ kind: "region", sheetId: reminderSheet.name, range: "A1:R6", maxChars: 5000 });
const reminderMiddle = await reminderWorkbook.inspect({ kind: "region", sheetId: reminderSheet.name, range: `A${Math.max(3, Math.floor(patientCount / 2))}:R${Math.max(3, Math.floor(patientCount / 2) + 3)}`, maxChars: 5000 });
const reminderLast = await reminderWorkbook.inspect({ kind: "region", sheetId: reminderSheet.name, range: `A${Math.max(3, patientCount)}:R${patientCount + 2}`, maxChars: 5000 });
const medicationFirst = await medicationWorkbook.inspect({ kind: "region", sheetId: medicationSheet.name, range: "A1:M6", maxChars: 5000 });
const medicationMiddleRow = Math.max(3, Math.floor(medicationRows.length / 2));
const medicationLastRow = medicationRows.length + 2;
const medicationMiddle = await medicationWorkbook.inspect({ kind: "region", sheetId: medicationSheet.name, range: `A${medicationMiddleRow}:M${medicationMiddleRow + 3}`, maxChars: 5000 });
const medicationLast = await medicationWorkbook.inspect({ kind: "region", sheetId: medicationSheet.name, range: `A${medicationLastRow - 2}:M${medicationLastRow}`, maxChars: 5000 });
const reminderErrors = await reminderWorkbook.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A", options: { useRegex: true, maxResults: 100 }, summary: "final reminder formula error scan" });
const medicationErrors = await medicationWorkbook.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A", options: { useRegex: true, maxResults: 100 }, summary: "final medication formula error scan" });
assert(reminderErrors.ndjson.includes("matched 0 entries"), "用药提醒存在公式错误");
assert(medicationErrors.ndjson.includes("matched 0 entries"), "用药方案存在公式错误");

const verification = {
  status: "passed",
  backend,
  patientCount,
  reminderRows: reminderRows.length,
  medicationRows: medicationRows.length,
  distinctSourceUserids: new Set(expectedUserids).size,
  distinctReminderUserids: new Set(reminderUserids).size,
  distinctMedicationUserids: new Set(medicationUserids).size,
  exactUseridOrderMatch: true,
  medicationMappingMatch: true,
  surgeryColumnPositionValid: true,
  surgeryColumnMatchesPayload: true,
  consumableColumnPositionValid: true,
  consumableColumnMatchesPayload: true,
  sourceMetadataMatchesPayload: true,
  combinedMedicationSource: payload.meta.combinedMedicationSource ?? "generated",
  sourceCombinedMedicationPreserved: payload.meta.combinedMedicationSource === "关联厂家用药" ? true : null,
  sourceMedicationPlanMatches: payload.meta.combinedMedicationSource === "关联厂家用药" ? true : null,
  medicationCountDistribution: Object.fromEntries([...new Set(payload.records.map((record) => record.combinedMedication.length))].sort().map((count) => [count, payload.records.filter((record) => record.combinedMedication.length === count).length])),
  uniqueMedicationPlanCount: payload.meta.uniqueMedicationPlanCount,
  minimumUniqueMedicationPlanCount: payload.meta.minimumUniqueMedicationPlanCount,
  surgeryNamesValid: payload.meta.productType === "用药" ? payload.records.every((record) => record.surgeryName === "") : payload.records.every((record) => record.surgeryName),
  chineseFrequencies: true,
  medicationTimesContainOnlyTiming: true,
  precautionsFourSectionsValid: true,
  medicationTimesAndPrecautionsMatchPayload: true,
  integerTreatmentDays: true,
  confirmationTimesValid: true,
  tableObjects: { reminder: reminderSheet.tables.items.length, medication: medicationSheet.tables.items.length },
  formulaErrors: { reminder: reminderErrors.ndjson, medication: medicationErrors.ndjson },
  inspectedRanges: {
    reminderFirst: reminderFirst.ndjson,
    reminderMiddle: reminderMiddle.ndjson,
    reminderLast: reminderLast.ndjson,
    medicationFirst: medicationFirst.ndjson,
    medicationMiddle: medicationMiddle.ndjson,
    medicationLast: medicationLast.ndjson,
  },
};
await fs.mkdir(path.dirname(reportPath), { recursive: true });
await fs.writeFile(reportPath, JSON.stringify(verification, null, 2), "utf8");
console.log(JSON.stringify({
  status: verification.status,
  patientCount,
  reminderRows: reminderRows.length,
  medicationRows: medicationRows.length,
  distinctReminderUserids: verification.distinctReminderUserids,
  distinctMedicationUserids: verification.distinctMedicationUserids,
  formulaErrors: verification.formulaErrors,
}));
