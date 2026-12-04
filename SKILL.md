---
name: generating-monthly-patient-medication-workbooks
description: Use this skill whenever a user asks “生成月度患者清单” or “生成不良反应清单 依据文件：... 产品：...” or provides a monthly patient Excel and wants individualized 联合用药、处方清单、器械手术方案、用药提醒、用药方案 or product-aware 不良反应 workbooks, or asks 生成洞察报告、生成患者调研访谈、生成深度访谈 from service Excel files to create Word reports. It preserves the required userid scope exactly, derives clinically supported content from patient data, authors from bundled templates, and verifies final Excel files.
metadata:
  version: "1.24.4"
---

# 生成月度患者用药清单

把月度患者基础数据转换为可审计的“用药提醒”和“用药方案”工作簿，并支持不良反应清单、患者洞察报告与患者调研访谈。以确定性脚本处理 userid、模板和校验；以经核对的产品说明书和诊疗依据制定本次产品规则。

环境中有 `spreadsheets:Spreadsheets` 时使用它完成表格制作与视觉核验；它不是安装本技能的必需子技能。Excel脚本自动优先使用可用的 `@oai/artifact-tool`，缺少该运行库时使用内置 `openpyxl + Pillow` 备用后端，保留相同数据校验与首/中/末段预览。不得仅因缺少表格技能停止。首次运行、迁移电脑或遇到依赖错误时，先阅读 [references/workbook-runtime.md](references/workbook-runtime.md)，运行环境检测；依赖确实缺失时按检测结果安装或配置，不能跳过校验。

## 解析请求

先区分工作流，显式触发词优先；各流程使用各自的输入契约：

- `生成洞察报告`：执行 [references/insight-report-workflow.md](references/insight-report-workflow.md)。需要产品、服务周期，以及月度患者清单、患者随访、症状自评、用药提醒四类必填 Excel，可选不良反应清单（常用五表）；兼容原6/7表输入；输出九章 Word 报告。
- `生成患者调研访谈` 或兼容指令 `生成深度访谈`：执行 [references/patient-interview-workflow.md](references/patient-interview-workflow.md)。需要调研时间、调研数量，以及月度患者清单、患者随访、症状自评、用药提醒、不良反应清单五表，兼容原六表组合。`调研方式` 默认为深度访谈；电话随访输出1份明细 Word，深度访谈输出分析和明细共2份 Word。默认已授权AI模拟访谈，无需人工确认，直接生成完整问答和对应分析，不因缺少真实访谈原文退回提纲。模拟文件名含“模拟”，交付时说明情景性质；用户明确要求真实访谈或仅提纲时按该要求执行。
- 患者访谈记录明细 Word 的主标题固定为“患者访谈记录明细”，不得添加产品名称；“一、调研对象概述”的总体样本文案不得包含产品名称，不写“使用/应用/接受某产品”等措辞，按实际人数和严重程度写作，例如“本次调研访谈14位发生中度不良反应的患者”。交付文件名继续使用 `<产品>_患者访谈记录明细_<YYYY-MM>[_模拟].docx`，分析报告及逐人内容中必要的产品分析不受此限制。
- 两项 Word 功能使用当前技能内置 DOCX 模板；洞察报告固定结构和访谈模板包克隆方式各自独立。生成 Word 时使用可用的 `documents:documents` 完成排版及视觉核验，或按参考流程直接调用可用的 `render_docx.py`；缺少渲染环境时如实记录未完成视觉核验。
- 深度访谈两份报告的概况表首列固定为“序号”、第二列固定为“姓名”；序号按 `selectedPatients` 入选顺序从 1 连续编号，姓名取对应患者主表姓名。逐人标题、正文及引语署名继续使用姓名替代 P01、P02 等患者编号，完整患者ID保留用于核验；每位患者的逐人访谈表字段和两列结构不变。姓名映射与缺失处理见访谈流程。

- 文案包含 `生成不良反应清单 依据文件：... 产品：... 服务周期：YYYY-MM-DD 至 YYYY-MM-DD` 时，执行下方“不良反应清单流程”；`产品` 和 `服务周期` 必填，不要求 `产品类型`。
- 文案包含 `生成月度患者清单` 且提供公司、产品类型和产品名称时，执行原有用药/器械流程。

## 不良反应清单流程

适用于：`生成不良反应清单 依据文件：/path/月度患者清单.xlsx 产品：血栓通胶囊 服务周期：2026-08-01 至 2026-08-15`。

1. 阅读 [references/input-output-contract.md](references/input-output-contract.md) 和 [references/adverse-reaction-generation-rules.md](references/adverse-reaction-generation-rules.md)。
2. 在可写任务目录运行 `scripts/extract_patients.py`，只读取输入，不改写输入文件。
3. 将用户提供的服务周期拆成开始日期和结束日期，运行：

   ```bash
   python scripts/generate_adverse_reactions.py \
     --patients patients.json --product "产品名称" \
     --service-start 2026-08-01 --service-end 2026-08-15 \
     --output adverse-reactions.json
   ```

   缺少处理结果/转归或备注且用户授权情景补全时，追加 `--simulate-missing-factual-fields`；不带此参数且字段缺失时停止生成。脚本只筛选患者标签严格等于“轻度患者”“中度患者”或“重度患者”的记录；其他标签不输出。发生时间必须严格晚于激活时间，并按激活时段固定生成：激活时间早于 `12:00:00` 时为激活日期加1天的下午 `12:00:00` 至 `21:59:59`；激活时间等于或晚于 `12:00:00` 时为激活日期加2天的上午 `07:30:00` 至 `11:59:59`（北京时间，含两端）。通过 userid 哈希在对应半日窗口的整秒闭区间内确定性选择具体时间；目标日期或完整窗口超出服务周期时停止生成，报告 userid、激活时间、目标日期/时段和服务周期，不得截断、顺延或跳过目标患者。发现途径只能为“AI用药随访发现”或“患者自评反馈”。症状描述需写明患者疾病、实际年龄和年龄段，并由 userid 稳定选择主要症状、伴随表现和发生模式，避免同类患者使用单一固定模板。
4. 使用 [assets/adverse-reaction-template.xlsx](assets/adverse-reaction-template.xlsx) 构建工作簿：

   ```bash
   CODEX_NODE_MODULES=... node scripts/build_adverse_reaction_workbook.mjs \
     --payload adverse-reactions.json \
     --template assets/adverse-reaction-template.xlsx \
     --output OUTPUT_DIR/不良反应清单.xlsx \
     --preview-dir OUTPUT_DIR/previews
   ```

   5. 运行 `scripts/verify_adverse_reaction_workbook.mjs --payload adverse-reactions.json --workbook OUTPUT_DIR/不良反应清单.xlsx --report OUTPUT_DIR/verification.json`，独立检查发生时间晚于激活时间、符合固定日期/半日规则（报告字段 `occurrenceTimesMatchActivationPeriodRule`）、处于 `meta.servicePeriod` 内且与 payload 一致，并检查首段、中段和末段预览。只有校验通过后才交付工作簿。
6. 默认将结果写入输入文件同级目录；若用户指定输出路径，使用指定路径；目标已存在时附加时间戳，不覆盖。

不良反应内容必须结合患者疾病、年龄、性别、过敏史、患者标签和用户提供的产品名称。症状描述不得包含当前产品信息（包括产品名称、商品名、规格等），仅描述患者疾病、年龄、症状及发生模式。轻度患者的“不良反应症状描述”“与用药关系分析”“处理措施”不得出现“人工核实”“人工复核”“人工确认”“人工审核”等人工核验措辞。所有严重程度的关系分析不得包含当前推广产品的正式名、商品名、简称、已知别名或“本品”“该产品”等回指文案；使用“现有用药”“用药时间”等中性表达，只写可能的时间关联并保留疾病、年龄和其他合并因素解释。不得把推测写成已确认发生，不得虚构剂量、检查结果、好转/痊愈或确定性因果关系。逐行字段不得添加“结构化草案：”“人工审核草案：”等固定前缀。`severityGrade` 仅为严重程度建议，最终等级由系统规则确定。构建器和独立验证器必须执行上述文案校验。目标患者不少于20人时必须统计症状描述重复率；若同一疾病和年龄段被单个固定描述主导，应先扩充分层组合再生成工作簿。

所有严重程度的症状描述、关系分析、处理措施、处理结果/转归和备注均不使用“待核对”“需核对”“待随访核实”“尚待确认”“尚不明确”“未提供”等核验占位文案。症状描述和处理措施可写具体观察项目、记录内容和评估建议；缺少实际症状事实时写“症状观察重点为……”，不写成“患者已出现……”。处理结果/转归和备注必须为非空字符串：有实际记录时按记录填写；缺少实际记录且用户授权情景补全时，使用 `--simulate-missing-factual-fields` 生成简洁的情景内容，不依据症状、严重程度或计划推断确定性疗效、检查结果或已执行处置。情景补全仅在内部元数据记录 `meta.simulation` 与逐患者 `simulatedFields`，输出文件名增加“模拟”；工作表标题、单元格、批注和备注文案不得出现“模拟、虚构、情景生成、示例”等提示。未授权补全而缺少实际记录时停止，不输出空白字段。两列禁止“是否出现”“有无”“可能好转”等不确定文案，以及“源表AE为‘否’”“依据文件”“非已证实事件”等源文件说明或事件未证实说明；不得删除限定词后改写成已发生事实。月度 Excel 模板无需新增列。关系分析中“可能存在时间关联”“不能确认因果关系”等必要医学审慎判断保留。生成器、构建器和独立验证器共同校验字段非空及禁用措辞；构建器和独立验证器还检查全部五个文案字段，报告字段为 `narrativesExcludePendingVerificationWording`。

不良反应流程从用户文案提取三个参数：

- `依据文件`：输入 `.xlsx` 的绝对路径。
- `产品`：必填，保留用户提供的规范名称，不自行替换。
- `服务周期`：必填，格式为 `YYYY-MM-DD 至 YYYY-MM-DD`；对应脚本 `--service-start` 和 `--service-end`，保存到 `meta.servicePeriod.start/end`。缺失时先要求补充，不得从激活月份或当前日期推断；非法日期或开始日晚于结束日时停止生成。

不良反应流程需要患者标签和有效激活时间；支持标准18列源表及新增“关联厂家用药”的19列源表，两者均允许省略“患教内容阅读次数”一列（分别为17列、18列）。直接读取缺列源表，不补列、不补造阅读次数、不改写源文件；其他字段及顺序仍严格校验。13列用药提醒表缺少患者标签或激活时间时，要求补充符合上述契约的月度源表，不得用用药方案确认时间替代激活时间。

原有用药/器械流程提取 `依据文件`、`公司`、`产品类型` 和 `产品名称`；`公司` 必填，并写入 product profile 的 `companyName` 和 payload 的 `meta.companyName`。

输入文件可为标准 18 列月度患者源表、在标准18列基础上新增一列“关联厂家用药”的19列源表，也可为旧版 13/14/15 列、新版 16 列、审核模板 17 列或生成结果回读的 18 列“用药提醒”表。月度源表的“患教内容阅读次数”为可选列：无厂家列时允许17/18列，仍标记为 `monthlyPatient18`；有厂家列时允许18/19列，仍标记为 `monthlyPatient19`。厂家列可位于任意位置，去掉该列后其余表头及顺序必须精确符合标准18列或仅省略患教列的17列；不按总列数猜测布局，不补造阅读次数。保留激活日期并按月度规则生成确认时间，厂家原文保存在 `sourceCombinedMedication`，执行相同的固定品种规则。其他额外列、重复表头或缺失列仍拒绝。新版 16 列在“既往过敏史”后增加“用户类型、来源任务ID、来源月份”；17 列在来源三列后增加“手术名称”（兼容“手术方案”）；生成结果 18 列再增加“手术名称、耗材名称”。识别为提醒表时，沿用已有的 `用药方案确认时间`，不把它改名为激活时间，也不从旧 `手术名称`、`耗材名称`、`联合用药` 或 `用药方案` 文本反推临床事实；来源三列逐患者原值透传，空值保持为空，不推断来源任务或月份；缺少的激活日期、联系方式等字段保持为空。

上述提醒表缺少 `联合用药` 列而有 `关联厂家用药` 列时，直接将该列逐患者原值作为输出“联合用药”，跳过该字段的生成，原单元格不追加、替换或重排药名。提取器将原文保存在 `patients[].sourceCombinedMedication`，并将 `combinedMedicationSource` 标记为 `关联厂家用药`，生成器透传至 `meta.combinedMedicationSource`；构建器据此写入 M 列，最终验证器核对原值。不要求用户修改源 Excel。已有 `联合用药` 列时不启用备用映射，不合并两列；额外列仍按固定表头契约校验。提取 JSON 保留源表头，最终输出列名仍为 `联合用药`。

关联厂家用药限定全部方案的药品品种和顺序：用药方案、处方和逐药明细必须与源列一致，列一种只生成一种，列多种逐一生成；禁止自动补充其他药、强插当前产品或为去重换药。只在内部按括号外的顿号、逗号、分号或换行解析药名，M列原文不变。逐药精确匹配当前患者疾病profile中的 `drugName`，不猜测通用名或商品名；空值、重复品种、括号不匹配、药名未知、匹配不唯一或缺少给药依据时停止并报告userid，不补药、不跳过患者。提取时空值保持为空，生成时不把空值当成自动选药授权。

源文本不是临床证据，只限定提醒涉及的品种，剂量、频次、疗程及注意事项仍须由说明书/指南和患者资料支持。此模式跳过自动选药、候选扩充和用药类默认数量/产品首项规则，内部 `records[].combinedMedication`、处方、用药方案及逐药明细严格对应解析后的源清单，构建器与最终验证器均核对。过敏、禁忌、给药及器械至少3种疾病治疗药的安全校验不放宽；遇到冲突停止，不擅自替药。逐药注意事项明确仅针对所列药品生成提醒，不代表完整治疗方案，需经医师或药师审核。旧 `手术方案` 不作为术式依据。下文关于自动选择及最低数量的规则适用于 `generated` 来源；关联厂家来源执行本段限定品种例外。

典型触发：

```text
生成月度患者清单
依据文件：/绝对路径/**用药提醒**.xlsx
公司：公司全称
产品类型：用药
产品名称：产品名称
```

输入、输出及 profile 契约见 [references/input-output-contract.md](references/input-output-contract.md)。临床生成边界见 [references/clinical-generation-rules.md](references/clinical-generation-rules.md)，每次生成前必须阅读全文。

## 执行流程

1. 在可写的任务目录中工作，绝不改写输入文件。使用 `scripts/extract_patients.py` 读取患者表：

   ```bash
   python scripts/extract_patients.py --source INPUT.xlsx --output patients.json
   ```

   提取结果的 `inputFormat` 为 `monthlyPatient18`、`monthlyPatient19`、`medicationReminder13`、`medicationReminder14`、`medicationReminder15`、`medicationReminder16`、`medicationReminder17` 或 `medicationReminder18`。月度源表允许省略患教列，格式标记不变；患者标签统一使用“正常”表示无风险标签，兼容旧值“无”和当前值“正常”：旧值“无”在提取后规范化为“正常”，其他标签保持原值。各用药提醒格式必须有合法的 `用药方案确认时间`；提取器将其保留为 `sourceConfirmationTime`，生成器会原样复用该确认时间，验证器不要求不存在的 `activateTime`。新版来源字段保存为 `userType`、`sourceTaskId` 和 `sourceMonth`。

2. 查看 `patients.json` 的疾病、年龄、性别、过敏史和 AE 分布。按 `ceil(患者数/100)` 计算用药方案建议去重目标，即每增加 100 条记录增加 1 组，用于优先丰富方案多样性但不作为生成阻断条件。核对当前产品的药品说明书/监管信息及每个疾病直接相关的指南，建立 `schemaVersion: 2` 的 `product-profile.json`；其中 `companyName` 必须精确保存用户“公司：”参数。不要从示例产品复制药物；每个疾病治疗候选药必须声明 `role: diseaseTreatment`、疾病关联理由和药品依据。
3. profile 中把当前药品设为 `baseMedication`；仅把复溶液等与产品直接绑定的辅助品放入 `directProductAdjuncts`。按输入中的疾病分别建立 `diseasePlans`，每个方案都要有疾病条件、独立依据、`allowProductOnly` 和 `medicationGroups`。疾病方案未设置数量字段时，默认至少 3 种联合用药和至少 2 种疾病治疗药；只有产品说明书或直接相关指南支持时，才可为单药或双药方案设置 `minimumCombinedMedicationCount` 、`minimumDiseaseMedicationCount` 和非空 `medicationCountRationale`。念珠菌性阴道炎、复发性阴道念珠菌病、混合性阴道感染和二重感染等可能适用克霉唑阴道片单药或双药方案的疾病，必须由本次 profile 的证据明确配置，不能依据疾病名称自动放宽。每位患者必须且只能匹配一个 `diseasePlan`，并从该方案中选出该方案宣告的最少疾病治疗药；直接产品辅助品不计入疾病治疗药数量。优先为每个药组配置多个同疾病、同治疗角色且有依据的安全候选；同一药品的已核实规格、剂量、频次、时段或疗程变体使用 `regimenVariants` 配置，并逐变体提供药品依据，生成器按输入顺序对安全候选组合和变体做确定性轮换。
   当前产品、直接产品辅助品、疾病治疗候选药和自动检索补充药都必须通过患者级过敏筛选：既检查 profile 的 `avoidIfAllergyContains`，也检查药名（去除常见剂型后）是否直接命中过敏史；复杂交叉过敏关系必须由 profile 明确配置。最终输出前再次校验全部待输出药物，任一药物与既往过敏史冲突即停止生成，并提示 userid、过敏史、冲突药名和人工审核/安全替代方案要求，不得仅在注意事项中标记后继续输出。
   如果某个已匹配疾病方案在过敏/禁忌筛选后低于该方案声明的最低疾病治疗药数，默认自动联网检索高可信来源并尝试补充候选；可通过环境变量 `AUTO_MEDICATION_SEARCH=0` 关闭。检索只接受白名单官方/指南来源，不把搜索摘要当作药品依据；候选必须带完整规格、剂量、途径、频次、时间和疗程字段；候选字段不完整、无来源或仍不足该方案门槛时保持停止。检索过程写入 payload `meta.searchAudit`，不改写输入文件。
4. 若 `产品类型=器械`，先核对当前产品的适用范围，再在本次产品 profile 中按患者疾病建立规范 `surgeryRules`，每位患者必须且只能匹配一条非空术式规则；联合用药按出院后康复用药选择，不能沿用仅适用于住院或术中的药品。每种候选药及给药变体须明确 `careStage: "postDischarge"`、非空 `dischargeRationale` 和支持该出院后方案的 `evidence`，具体规则见临床生成规则。月度患者清单默认已授权AI模拟：缺少具体部位、实际术式或器械适用依据时，不再因证据不足要求人工确认；AI结合当前产品、患者疾病及医学常识建立 `simulatedSurgeryRules`，输出规范术式，在内部 `assumptions` 和 `rationale` 中记录假设及缺口。规则格式见输入输出契约。缺少补全规则时先由AI补齐再运行生成器，不得把原不确定文案简单删掉当作事实。不得宣称假设证明真实手术发生、器械获批用途或已开立医嘱。用户明确要求真实记录时设置 `allowSimulation: false`，按真实依据生成。
   缺少出院处方、用药指征或康复症状时，月度清单按AI情景补全继续生成，不再仅因原表未提供这些资料而停止。设置 `allowMedicationSimulation: true`，为相应疾病方案提供 `medicationScenario.assumptions` 和 `rationale`；生成器逐患者保存 `meta.medicationSimulationAudit` 并设置 `meta.simulation`。补全不得改写已知疾病、过敏史及源确认时间，不得虚构引用、检查结果或已批准医嘱；逐药仍须有真实药品依据，满足出院阶段、禁忌及数量要求。真实记录模式关闭补全。格式和边界见两份契约参考文件。
5. 生成 payload：

   ```bash
   python scripts/generate_payload.py \
     --patients patients.json --profile product-profile.json --output payload.json
   ```

6. 使用内置模板生成工作簿。已有表格运行库时可把工作区依赖提供的 `node_modules` 路径放入 `CODEX_NODE_MODULES`；否则直接运行相同命令，自动使用备用后端，详见运行环境参考：

   ```bash
   CODEX_NODE_MODULES=... node scripts/build_workbooks.mjs \
     --payload payload.json \
     --reminder-template assets/medication-reminder-template.xlsx \
     --medication-template assets/medication-list-template.xlsx \
     --output-dir OUTPUT_DIR
   ```

7. 对脚本返回的两个工作簿运行 `scripts/verify_workbooks.mjs`。用药提醒固定输出 18 列：G 列后依次为 H“用户类型”、I“来源任务ID”、J“来源月份”、K“手术名称”、L“耗材名称”、M“联合用药”；K 列逐行写入 `records[].surgeryName`。M 列在 `meta.combinedMedicationSource=关联厂家用药` 时逐行原样写入 `sourceCombinedMedication`，否则使用内部生成药名列表。仅当 `companyName` 精确等于“商联医药(河南)有限公司（器械）”且产品类型为器械时，L 列逐行填写当前产品名称；其他场景留空。用药方案固定输出 13 列，在“姓名”后依次增加“用户类型、来源任务ID、来源月份”，同一患者的逐药行重复三项来源字段。验证实际工作簿的来源元数据、列位置、术式、耗材和药物映射，不能只检查 payload。检查首段、中段、末段预览；任何 userid、来源字段、术式、耗材、药物映射、频次、时间、疗程或公式错误都必须修复后重跑。
8. 仅在全部校验通过后，把两个最终 `.xlsx` 复制到用户期望的目录。默认输出到输入文件同级目录，文件名分别为 `用药提醒_<产品名称>.xlsx` 和 `用药方案_<产品名称>.xlsx`；发生任何情景补全或本次显式采用AI模拟时，两份文件名都加 `_模拟`。最终文件标题、正文、单元格、工作表名、批注及备注中不写“模拟”字样；AI模拟标记及假设仅留在内部 JSON 和文件名。临床注意事项正常保留，源确认时间不得表述为新方案批准时间。若已存在则附加时间戳，不覆盖。

## 不可放宽的规则

- 器械流程每位患者的“联合用药”必须为3～5种不同药品，均为对应疾病的出院后康复用药；器械产品本身不计入药品数。器械 `minimumCombinedMedicationCount` 与 `minimumDiseaseMedicationCount` 默认均为3，不允许配置为1或2，也不因AI模拟或 `allowProductOnly` 绕过。安全候选不足时补充有直接依据的候选并重新筛选，仍不足则报告原因；不得为凑数加入无关药。生成器、构建器和最终验证器均执行该数量校验。
- 器械“联合用药”、处方和逐药方案必须使用同一批出院后康复药品；自动检索和关联厂家固定品种同样要求出院后阶段、理由及依据。仅住院/术中适用或依据不足时停止并报告userid，不擅自替换厂家原文。生成器在内部 `medicationItems` 保留 `careStage`、`dischargeRationale`、`dischargeEvidence`，构建器和最终验证器均检查；不新增Excel列，结构标签不代替代理核对临床证据。
- “手术名称”只输出规范术式，不包含“模拟候选”“待确认”“部位未详”“适用性待核实”“可能”等不确定文案。依据不足时自动进入已授权的AI情景补全：按疾病生成完整术式、记录内部假设，覆盖全部患者，不以空值或漏行绕过。最终文件内容不出现“模拟”，两份文件名必须带“模拟”；内部 `meta.simulation` 和逐患者 `surgerySimulationAudit` 保留生成来源。该授权不放宽过敏、药物禁忌、剂量、用药数量等安全校验。
- 当 `companyName=商联医药(河南)有限公司（器械）` 且 `产品类型=器械` 时，`meta.consumableName` 和用药提醒“耗材名称”固定为当前产品名称，处方清单不能包含当前产品名称；生成器、构建器和最终验证器均执行该规则。其他公司或用药产品的“耗材名称”留空。
- 必须覆盖全部输入 userid，且不得新增、遗漏、改写或重排 userid。
- 每条生成记录只有 `userid`、`combinedMedication`、`prescriptionList`、`surgeryName` 四个键。
- 自动生成来源的用药产品 `combinedMedication` 必须达到当前患者唯一匹配 `diseasePlan` 声明的最低总用药数，首项必须是产品名称，并满足该方案声明的最低疾病治疗药数；方案未设置数量字段时回退3/2默认值。关联厂家来源严格使用源列品种和顺序，不执行用药类自动补药数量规则。`surgeryName` 必须是空字符串。
- 内部 `records[].combinedMedication` 列出所有实际生成药品的 `drugName`，有几种就列几种并保持生成顺序；不得省略、合并或截断。提醒表“联合用药”列优先执行上述关联厂家原值保留规则。
- `patients[].medicationPlan` 显示所有药品的“展示名称+每次用量”，用中文顿号连接，有几种就显示几种。展示名称只可使用 profile 显式配置的 `displayName`；未配置时回退 `drugName`，不得自行猜测商品名。
- 用药方案字段不得包含“用药草案：”、患者人口学描述、过敏史或审核说明等长文本；临床安全信息继续保留在逐药 `precautions` 和 `records[].prescriptionList`。
- 用药提醒的“用药方案”汇总字段不显示“（疼痛时）”“（恶心时）”“（便秘时）”“（按需服用）”等条件提示，兼容中英文括号；仅在拼接每次用量的展示文本时去除，不修改原始 `singleDose`、逐药明细、注意事项或处方中的启用条件。药名中的商品名括号及剂量换算括号保留。生成器、构建器和最终验证器执行相同展示规则。
- 用药方案“注意事项”逐药按“饮食禁忌、合并用药、用药观察、储存保存”四个方面生成，在同一单元格按上述顺序写成 `饮食禁忌：…；合并用药：…；用药观察：…；储存保存：…`，不得缺项或仅写通用审核提示。饮食要求、相互作用、观察项目及储存条件均须针对实际药品、剂型和患者，依据说明书/指南核对；不能统一套用忌口、冷藏、温度或开封期限。未查到依据时先补查，不把“未查到”写成“无禁忌/无相互作用”。具体字段格式、缺项处理和注意事项生成规则见输入输出契约及临床生成规则。
- 用药方案“注意事项”不得包含“需医师审核、药房核对”，也不得拆开写入“需医师审核”或“药房核对”，包括带 `**` 的加粗形式。生成器、构建器和最终验证器均拦截上述文案；发现后按药品依据重写对应内容，保留四项结构及具体临床安全信息。
- 用药方案“注意事项”不得出现“。；”“；；”“，。”等连续标点，包括仅隔空白的分隔标点。生成器去除每项首尾多余分隔标点，正文内部连续分隔标点合并为最后一个，四项之间统一用单个“；”连接；个体化及厂家来源追加说明同样处理。保留小数、时间、成对括号和引号的正常写法。构建器和最终验证器拦截残留连续标点。
- `prescriptionList` 与用药清单中的药名及顺序必须和 `combinedMedication` 完全一致，不得出现清单外药物。
- `frequency` 统一为 `每日N次`；`medicationTime` 只显示 `HH:mm` 具体时间点，多次用中文顿号连接，例如 `06:00、14:00、22:00` 或 `06:00、22:00`，不得包含“（随餐或餐后）”、餐前餐后、时段文字、备注或给药途径。用餐要求移入注意事项的“饮食禁忌”，其他安全备注移入“用药观察”，不得因简化时间字段而删除。profile须提供经核对的合理提醒时点，只有“早餐后”等描述而无具体时间时不得由脚本猜测，须先补齐profile。`treatmentDays` 为正整数。
- 结合疾病、性别、年龄、既往过敏史；当前产品、直接产品辅助品及疾病治疗药均不得与过敏史冲突。候选药冲突时选择有疾病依据的替代药；当前产品或直接产品辅助品冲突，或最终输出前任一药物仍冲突时停止生成，并指出 userid、过敏史、冲突药名和人工审核/安全替代方案要求。筛选后不足该疾病方案声明的最低疾病治疗药数时停止生成，并指出 userid、疾病、疾病方案和实际数量。
- 联合用药是针对当前患者疾病可候选联用的药品，不是表单中所有疾病的通用组合。不得在 schema v2 中使用 `baseCompanions` 或顶层 `conditionalGroups` 绕过疾病匹配。
- 不同疾病可以在各自独立依据支持下生成相同药品组合，但必须分别建立 `diseasePlan`；不得为制造差异而任意换药。
- 不得用无关药品凑数。维生素、护胃药、抗菌药或其他药物只有在当前患者疾病方案中有直接依据、满足药组条件且通过过敏/禁忌筛选时才可选用。
- `directProductAdjuncts` 中的复溶液、稀释液等可随产品输出，但直接产品辅助品不计入疾病治疗药数量，也不能用来达到方案的疾病治疗药门槛。
- `allowProductOnly` 仅为 schema v2 兼容字段；用药方案是否可只使用当前产品，必须由该方案的 `minimumCombinedMedicationCount: 1` 、`minimumDiseaseMedicationCount: 0` 和非空 `medicationCountRationale` 明确支持。
- 用药方案去重目标为 `ceil(患者数/100)`，即每增加 100 条记录增加 1 组，属于推荐优先级而非必须条件；记录数量越大，目标越高。生成器只在对应疾病方案内有直接依据且通过安全筛选的候选药及 `regimenVariants` 之间确定性轮换；去重以药品、规格、剂量、频次、时段和疗程的完整给药方案计算，并在 `meta` 中记录目标是否达成及差额。相同方案跨疾病仍只计 1 种。候选组合不足时可以继续生成，但不得用无关药品凑数；每位患者必须满足其匹配疾病方案的最低总用药数和疾病治疗药数。
- 所有方案均须在逐药注意事项或 `prescriptionList` 中注明需医师/药师审核，不作疗效承诺。
- 不良反应流程只输出轻度、中度或重度患者标签对应的 userid；每条记录必须包含 `userid`、`symptomDescription`、`severityGrade`、`treatmentMeasures`、`treatmentOutcome`、`remark` 六个结构化字段，六项均非空。症状描述不得包含当前产品信息；轻度患者的症状描述、关系分析和处理措施不得出现人工核验措辞；关系分析不得包含当前推广产品的正式名、商品名、简称、已知别名或产品回指文案。所有严重程度的五个文案字段均不得使用核验占位文案。处理措施依据症状生成；处理结果/转归和备注优先使用已有实际记录，缺失时仅在明确授权后模拟补齐；情景性质仅保存在内部元数据及文件名，单元格文案不得提示模拟，也不得出现源表说明或不确定事件文案；不得添加固定草案前缀。
- 不良反应症状描述必须包含对应疾病和实际年龄，按年龄段建立语境，并使用 userid 对主要症状、伴随表现和发生模式做可复现分流；不得仅按疾病和严重程度复用少量整段模板。
