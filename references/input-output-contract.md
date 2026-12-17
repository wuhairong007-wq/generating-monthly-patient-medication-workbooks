# 输入、输出和产品 Profile 契约

## 患者输入

工作簿第一张表第 1 行为标题，第 2 行支持以下列契约，顺序必须一致；仅月度源表的 `患教内容阅读次数` 为可选列，其他列不放宽。

月度用药/器械请求必须包含 `公司：公司全称`、`产品类型：用药或器械`、`产品名称：规范名称`。`公司` 原样写入 product profile 的 `companyName`；空值停止生成。

### 标准 18 列月度患者源表

`序号、患者唯一标识、姓名、激活日期、性别、年龄、联系电话、所属地区、疾病、既往过敏史、AI用药提醒次数、AI随访次数、症状自评完成次数、患教内容阅读次数、AI服务使用概况、本月是否发生不良反应（AE）、AE严重程度分级、患者标签`

允许仅省略 `患教内容阅读次数`，形成17列月度源表；其余字段及顺序必须完全一致。该列存在时仍须位于原位置，不能重复。两种布局均标记为 `monthlyPatient18`，此标记表示布局族而非实际列数。提取 JSON 的 `headers` 保留实际源表头，按原表头映射单元格，不补列、不填零、不补造阅读次数、不改写源 Excel。此兼容适用于月度清单和不良反应流程，不改变患者字段、userid顺序及统计口径。

`患者标签` 使用“正常”表示无风险标签，并兼容旧值“无”和当前值“正常”。提取时将精确旧值“无”规范化为“正常”；“轻度患者”“中度患者”“重度患者”等其他标签保持原值，空值不自动推断为“正常”。

### 19 列月度患者源表

在标准18列或仅省略患教列的17列中新增且仅新增一列 `关联厂家用药`，可放在“既往过敏史”后或其他位置，实际列数为19或18；移除厂家列后，剩余表头和顺序必须与上述两种月度布局之一完全一致。两者均为 `inputFormat=monthlyPatient19`，不按总列数猜测格式。保留 `activateTime`、患者标签、AE等原始字段，按月度规则生成确认时间，不要求源表已有确认时间。`combinedMedicationSource=关联厂家用药`，每位患者的 `sourceCombinedMedication` 原样保存空格、换行及分隔符，空值保持为空，生成时执行固定品种及空值停止规则。支持月度清单和不良反应流程；该列不是AE发生、患者实际用药或完整治疗的证据。不接受额外未知列、重复厂家列或同时新增两种用药列。

### 13 列用药提醒表

以下所有 13～18 列提醒表的 `方案链接` 仅参与表头匹配。忽略单元格内容，包括文本、公式和超链接目标；不检查是否为空、有效或可访问，不提取到患者记录、产品配置或检索请求。仅该列有值的空行不算患者。输出模板仍保留原列位置，不从源表复制链接。

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

### 14 列用药提醒表（兼容输入）

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、手术名称、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

### 15 列用药提醒表（旧版兼容输入）

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、手术名称、耗材名称、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

### 16 列用药提醒表（新版输入）

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、用户类型、来源任务ID、来源月份、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

### 17 列用药提醒表（审核模板输入）

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、用户类型、来源任务ID、来源月份、手术名称、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

该格式的 `手术名称` 列也接受 `手术方案`，仅用于识别布局，不提取旧术式内容。

### 18 列用药提醒表（当前输出及回读输入）

`序号、患者唯一标识、姓名、性别、年龄、疾病、既往过敏史、用户类型、来源任务ID、来源月份、手术名称、耗材名称、联合用药、用药方案确认时间、用药方案、用药周期、方案链接、本月是否发生不良反应（AE）`

13 列格式的 `inputFormat` 为 `medicationReminder13`，14 列格式为 `medicationReminder14`，15 列格式为 `medicationReminder15`，新版 16 列格式为 `medicationReminder16`，审核模板 17 列格式为 `medicationReminder17`，当前输出回读格式为 `medicationReminder18`。这些格式都没有激活日期，`用药方案确认时间` 是唯一的确认时间来源，必须非空且可解析；提取结果保留 `sourceConfirmationTime` 和 `confirmationTime`，并将 `activateTime` 置为空。新版三列分别保存为 `userType`、`sourceTaskId`、`sourceMonth`，逐患者原值转为文本透传，空值保持为空，不推断来源任务ID或来源月份。旧格式缺少三列时对应字段为空字符串。不得读取或解析旧 `手术名称`、`耗材名称`、`联合用药`、`用药方案` 来补造临床事实，手术名称和耗材名称必须根据本次公司、产品类型、产品名称与患者疾病重新生成。

源表 `用药方案`、`用药周期` 为空不阻断提取或本次生成：列头仍须符合契约，但单元格不是必填临床输入，两项由本次完整 profile 生成。缺少原处方时执行下方用药资料情景契约，不要求用户预填这两列；真实记录模式仍不得用情景代替缺失的实际处方。缺少给药依据或 profile 必填字段与源表空白是不同问题，前者必须先补齐，不能绕过。

所有提醒格式缺少 `联合用药` 列而有 `关联厂家用药` 列时，直接把逐患者原值写入输出“联合用药”，跳过该字段的生成；不追加、替换、拆分或重排药名，空值保持为空。其他列及顺序仍须满足对应契约。已有 `联合用药` 列时不做备用映射，不合并两列；额外列仍按固定表头契约校验。提取 JSON 的 `headers` 保留源表头，顶层 `combinedMedicationSource` 为 `关联厂家用药`，每位患者的 `sourceCombinedMedication` 保存原单元格文本（保留空格、换行及分隔符，空单元格转为空字符串）；其他输入的来源为 `generated`。不改写源 Excel，最终输出仍固定使用 `联合用药` 列名。

生成器将该来源标记保存至 `meta.combinedMedicationSource` 并透传 `patients[].sourceCombinedMedication`。关联厂家用药限定全部方案的药品品种和顺序：用药方案、处方和逐药明细必须与源列一致，列一种只生成一种，列多种逐一生成。内部按括号外的顿号、逗号、分号或换行解析，M列原文保持不变；逐药精确匹配当前患者疾病profile的 `drugName`，不猜测商品名/通用名。空值、重复品种、括号不匹配、药名未知、匹配不唯一或缺少给药依据时停止并报告userid，不补药、不跳过患者。源值不是临床证据，仅限定提醒涉及的品种，剂量、频次、疗程及注意事项仍需说明书/指南和患者资料支持。不得据此认定完整治疗或已开立医嘱。

此模式跳过自动配药、候选检索扩充及用药类默认数量/产品首项要求，不强插当前产品、不为去重换药。内部 `records[].combinedMedication` 必须等于解析后的源药名列表，处方、用药方案、逐药明细严格保持同样品种和顺序；构建器及最终验证器均核对实际工作簿。过敏、禁忌、给药及器械按模式执行的疾病治疗药数量校验不放宽；冲突药物直接停止，不擅自替换。逐药注意事项注明仅针对所列药品生成提醒，不代表完整治疗方案，需经医师或药师审核。下文自动选药及用药类最低数量规则仅适用于 `generated` 来源；缺少来源标记的旧payload按 `generated` 处理，旧 `手术方案` 不沿用。

`患者唯一标识` 作为 userid。空值或重复值直接停止；不要修复、补齐、转号或去重。

标准月度源表的 `inputFormat` 为 `monthlyPatient18`（有/无患教列分别为18/17列），新增厂家列的月度源表为 `monthlyPatient19`（有/无患教列分别为19/18列）。两种格式均按激活日期计算同月、且晚于激活时间的确认时间；各用药提醒格式则直接复用源确认时间。所有格式都必须将确认时间限制在 06:00:00–21:59:59，并在最终工作簿中与 payload 保持一致。

## Product Profile

每次产品都应新建 JSON，不能把某个示例药物硬编码为通用规则：

```json
{
  "schemaVersion": 2,
  "companyName": "公司：参数中的公司全称",
  "productType": "用药",
  "productName": "产品规范名称",
  "evidence": [
    {"title": "药品说明书/监管信息", "url": "https://...", "scope": "规格、用法、禁忌"}
  ],
  "baseMedication": {
    "drugName": "产品规范名称",
    "displayName": "产品规范名称(已核实商品名，可选)",
    "specification": "规格",
    "singleDose": "每次用量",
    "route": "给药途径",
    "frequency": "每日2次",
    "medicationTime": "06:00、22:00",
    "treatmentDays": 30,
    "precautions": {
      "饮食禁忌": "本次说明书核对的饮食及用餐要求",
      "合并用药": "本次说明书核对的相互作用及配伍要求",
      "用药观察": "本次依据支持的观察项目及个体化复核提示；需经医师或药师审核",
      "储存保存": "实际剂型及包装说明的贮藏条件"
    },
    "ageDoseRules": [{"ageMin": 65, "singleDose": "说明书支持的老年剂量"}],
    "femalePrecautions": "妊娠或哺乳期需告知医师",
    "malePrecautions": ""
  },
  "directProductAdjuncts": [
    {
      "drugName": "与产品直接绑定的复溶液",
      "specification": "规格",
      "singleDose": "每次用量",
      "route": "仅用于复溶",
      "frequency": "每日1次",
      "medicationTime": "08:00",
      "treatmentDays": 7,
      "precautions": {
        "饮食禁忌": "核对后的辅助品饮食要求",
        "合并用药": "仅按本次产品说明书核对后的配套要求使用",
        "用药观察": "核对后的配制及观察要求；需经医师或药师审核",
        "储存保存": "该辅助品包装标明的贮藏及配制后保存要求"
      },
      "role": "directProductAdjunct",
      "rationale": "产品说明书要求使用该复溶液"
    }
  ],
  "diseasePlans": [
    {
      "id": "某疾病联合用药方案",
      "when": {"diseaseContainsAny": ["疾病关键词"]},
      "evidence": [
        {"title": "某疾病诊疗指南", "url": "https://...", "scope": "本疾病的候选联合用药"}
      ],
      "allowProductOnly": false,
      "medicationGroups": [
        {
          "id": "有直接依据的疾病用药组",
          "when": {"ageMin": 18},
          "required": false,
          "alternatives": [
            {
              "drugName": "首选药",
              "displayName": "首选药(已核实商品名，可选)",
              "specification": "规格",
              "singleDose": "每次用量",
              "route": "口服",
              "frequency": "每日1次",
              "medicationTime": "22:00",
              "treatmentDays": 30,
              "precautions": {
                "饮食禁忌": "该药核对后的饮食要求",
                "合并用药": "该药核对后的相互作用要求",
                "用药观察": "该药核对后的观察要求；仅在医师确认本疾病指征后启用",
                "储存保存": "该药实际包装标明的贮藏要求"
              },
              "role": "diseaseTreatment",
              "diseaseRationale": "该药用于当前 diseasePlan 对应疾病的治疗或风险管理",
              "evidence": [{"title": "疾病用药依据", "url": "https://...", "scope": "该药与当前疾病的关联"}],
              "avoidIfAllergyContains": ["相关过敏关键词"]
            }
          ]
        }
      ]
    }
  ],
  "surgeryRules": [],
  "globalNotes": ["需经医师或药师审核，不作疗效承诺"]
}
```

schema v2 不得包含顶层 `baseCompanions` 或 `conditionalGroups`。疾病治疗药必须放在对应 `diseasePlan.medicationGroups`中。

每个 `diseasePlan.when` 必须包含 `diseaseEqualsAny` 或 `diseaseContainsAny`，每位患者必须且只能匹配一个疾病方案。无匹配或多匹配直接停止生成。

`allowProductOnly` 必须显式填写布尔值，用于 schema v2 兼容和器械流程判断。疾病方案未设置 `minimumCombinedMedicationCount` 和 `minimumDiseaseMedicationCount` 时，用药流程默认分别为 3 和 2。只有产品说明书或直接相关指南支持时，方案才可以声明较低的数值，并提供非空 `medicationCountRationale`。例如，单药方案可使用 `1/0`，双药方案可使用 `2/1`。直接产品辅助品不计入疾病治疗药数量；实际数量不足对应方案门槛时停止生成。

不同疾病可以在分别配置疾病方案和独立依据的前提下使用相同候选药，但最终完全相同的用药方案跨疾病只计 1 种。用药方案去重目标为 `ceil(患者数/100)`，即每增加 100 条记录增加 1 组，属于推荐优先级而非必须条件；记录数量越大，推荐目标越高。每个疾病方案应优先配置足够的同疾病、同治疗角色候选药；同一药品有多种说明书或直接相关指南支持的给药方案时，可使用 `regimenVariants` 配置每种变体的规格、剂量、途径、频次、时段、疗程、注意事项和药品依据。生成器按输入顺序在通过过敏/禁忌筛选的候选组合和变体间确定性轮换。去重以药品、规格、剂量、频次、时段和疗程的完整给药方案计算；候选组合不足时继续生成并记录实际值与目标差额，不得用无关药品凑数。

`when` 可使用：`diseaseEqualsAny`、`diseaseContainsAny`、`genderAny`、`ageMin`、`ageMax`、`allergyContainsAny`、`allergyNotContainsAny`、`aeEqualsAny`。同一对象中的条件为 AND，数组内部为 OR。

每个候选药可使用 `avoidIfAllergyContains`，用于成分、药物类别或已知交叉过敏关系；复杂交叉过敏不得仅由药名猜测，必须在 profile 明确配置。脚本还会检查药名（去除常见剂型后）是否直接命中过敏史，例如“阿司匹林过敏”会排除“阿司匹林肠溶片”。当前产品、直接产品辅助品、疾病治疗药和自动检索补充药均须通过患者级过敏筛选；最终输出前再次检查全部待输出药物。候选药冲突时按顺序选择有疾病依据的安全替代药；当前产品或直接产品辅助品冲突，或任一药物在最终输出前仍冲突时，停止生成并指出 userid、既往过敏史和冲突药名，要求补充安全替代方案或人工审核。没有安全替代且 `required=false` 时跳过，不得随意补药。

器械 profile 的 `surgeryRules` 结构：

`companyName=商联医药(河南)有限公司（器械）` 且整批 `sourceCombinedMedication` 去除首尾空白后逐行精确等于当前 `productName` 时，该厂家列只登记耗材。提取结果保留来源和原值，payload 的 `meta.combinedMedicationSource` 改用 `generated`，提醒表 L 列填写耗材，M 列及逐药方案使用独立生成的出院后药品。混填、空值或其他公司不触发此例外；下述出院后安全校验及最低药品数不变。

器械演示的 `minimumCombinedMedicationCount` 和 `minimumDiseaseMedicationCount` 默认均为1，须满足 `1 <= minimumDiseaseMedicationCount <= minimumCombinedMedicationCount <= 5`。真实模式（`allowSimulation: false`）默认均为3，两个门槛均不得低于3。每位患者须有与当前疾病直接相关、有出院后依据的不同药品，联合用药实际总数不得超过5种。器械不列入 `combinedMedication` 或计数，直接产品辅助品不计入疾病治疗药数。生成器在器械 payload 写入 `meta.allowSimulation`，构建器和最终验证器据此与患者级门槛独立校验；没有该标记的旧 payload 以3为最低值。`allowProductOnly` 不绕过门槛。

器械流程所有候选药在原有给药字段之外，必须提供 `careStage: "postDischarge"`、非空字符串 `dischargeRationale` 和非空 `evidence` 数组；每条依据的 `title`、`url`、`scope` 均为非空字符串，内容须支持当前疾病在出院后使用该具体给药方案。每个 `regimenVariants` 变体必须独立提供上述字段，不从基础药物继承出院后适用理由和依据。仅住院或术中适用的药品不能用于填充清单；不能从术式或剂型推断出院适用性。具体医学判断见临床生成规则“器械出院后康复用药”。

自动检索候选执行同样要求；关联厂家来源还须保留原文及品种顺序，若所列药物与出院后阶段冲突或缺少依据，停止并报告userid及药名，不自动替药或补药。候选不足3种时仍停止，不用住院用药凑数。

```json
[{"when": {"diseaseContainsAny": ["疾病"]}, "surgeryName": "规范手术名称"}]
```

`surgeryRules` 仅适用于当前 `productName`，优先依据器械说明书/监管适用范围及患者疾病建立，profile 的 `evidence` 记录真实来源。每条规则必须有非空 `diseaseEqualsAny` 或 `diseaseContainsAny` 和非空 `surgeryName`。无匹配或名称带不确定表述时，默认允许AI建立并使用下列情景补全规则；多匹配仍须整理为唯一规则。用药产品的 `surgeryName` 始终为空。

```json
{
  "allowSimulation": true,
  "simulatedSurgeryRules": [{
    "when": {"diseaseEqualsAny": ["疾病名称"]},
    "surgeryName": "规范手术名称",
    "assumptions": ["AI为缺失的病变部位或具体情景所作假设"],
    "rationale": "该术式与疾病的联系及当前证据缺口；不作为真实手术或获批用途证明"
  }]
}
```

`allowSimulation` 默认 `true`，无需人工确认；明确真实记录请求设为 `false`。AI负责在调用脚本前补齐疾病专属情景规则，脚本不内置某个产品的通用术式。每条匹配情景规则必须有规范名称、非空假设列表和理由；生成器将使用情况写入 `meta.surgerySimulationAudit`，每项含 userid、产品、疾病、术式、缺口原因、假设及理由，并自动设置 `meta.simulation: true`。显式整批模拟可在 profile 设置 `simulation: true`。此元数据不写入最终工作簿；也不授权伪造引用、器械获批范围或放宽药物安全校验。

### 用药资料情景契约

月度用药默认用于系统演示。四项参数齐备后无需再次确认。重跑时在新目录重新提取，以当前源表为准，不用旧批次的差异或已解决的冲突要求用户确认。带 `--profile-draft` 时提取器在标准输出附加 `researchTasks`，列出本地待查药品、六项给药字段、四项注意事项和疾病规则。AI 只用规范化的药品名、病名等公开词汇发起检索，按[系统演示取值](clinical-generation-rules.md#系统演示取值)完成第 4～6 步。用户无需提供临床确认材料。缺少体重时允许保留有出处的单位体重用量范围（如 `mg/kg`）。演示取值写入 `baseMedication` 或对应药品，取值理由记入情景，不能将假设冒充 `evidence[].regimen`。生成器保留 `meta.evidence` 与按规则 ID 索引的 `meta.medicationResearchByPlan`。`searchEnabled` 和 `searchAudit` 仅描述脚本扩充候选药的检索。仅在两份文件名中标注 `_模拟`。工作表名称、标题、单元格、批注和备注不得含演示、模拟或非医嘱标记。`singleDose` 只保留用量、单位和必要的用药条件，提醒汇总沿用同一规则。

演示模式中的产品适应证与源疾病名称相近但不完全相同时，按[相近诊断的演示情景](clinical-generation-rules.md#相近诊断的演示情景)为每个原病名建立唯一规则。资料只支持产品适应证时，`evidence[].scope` 如实描述其适应证；诊断关联只能作为 `medicationScenario.assumptions` 和 `rationale` 中的演示外推，不得伪装成直接疾病依据或患者病史。此情景不放宽药品过敏、禁忌及其他已知安全限制。

月度用药草稿已设 `simulation: true`、`allowSimulation: true`、`allowMedicationSimulation: true`。关联厂家全批固定当前单品种时，草稿逐病种预置条件性假设；助手须按实际适用范围核对并补充各组依据和理由。默认将完整参数一次写入 `baseMedication`，各病种独立匹配后共用，不需要逐人填写。原有 `baseMedication.when` 搭配同名候选药的条件配置继续有效。

同一批查证资料中已结构化记录给药参数时，允许在顶层 `evidence` 的一条来源内附 `regimen`，供上述固定单品种情景直接使用。来源包含非空 `title`、`url`、`scope`；`regimen` 仅包含 `specification`、`singleDose`、`route`、`frequency`、`medicationTime` 五个非空字符串和正整数 `treatmentDays`。`baseMedication` 仍提供药名、四项注意事项和安全筛选；其中已填的给药参数须和共享依据一致。无需另设运行模式，不向用户索要配置。

每个 `diseasePlans[].evidence` 可用相同结构给出一套完整的病种专属 `regimen`，仅在该规则内整套替代共享参数，不跨来源拼凑。每层只选一套；适用范围、注意事项或过敏排除不同且无法共享时使用原有条件配置。结构化参数不与 `baseMedication.when`、`regimenVariants` 或候选药组混用；病种专属参数与年龄剂量调整并存时按年龄拆分互斥规则。真实记录、器械或非固定当前单品种不使用此简写。脚本只解析本次显式记录的参数，不从引用文本、病名、假设或其他批次推导剂量。

月度流程的情景补全同时适用于 `产品类型=用药` 和 `产品类型=器械`，含关联厂家固定品种来源，不限于出院康复。默认按已授权的AI情景补全继续，用户要求真实记录时除外；先根据患者疾病和说明书/指南完善全部给药字段及依据，再在 profile 设置 `allowMedicationSimulation: true`，并在需要补全的相应疾病方案添加：

```json
{
  "medicationScenario": {
    "assumptions": ["与已知疾病相容、原表缺失的用药情景前提；器械使用出院康复情景"],
    "rationale": "各前提与用药指征的联系，以及不能作为真实病史或医嘱的边界"
  }
}
```

生成器要求显式开启用药情景，且 `allowSimulation` 不为 `false`；文件名含“模拟”不代替此配置，也不构成给药依据。缺少假设或理由时拒绝；`specification`、`singleDose`、`route`、`frequency`、`medicationTime`、正整数 `treatmentDays`、四项注意事项及药品依据仍须完整。情景不绕过过敏、禁忌或关键给药条件，不能任意猜填剂量/疗程；器械仍校验出院依据及对应模式的数量门槛。用药产品关联厂家来源列一种只生成一种，不自动补足3种、不为去重轮换剂量。

逐患者记录 `meta.medicationSimulationAudit`，每项包含 `userid`、`disease`、`planId`、`drugNames`、`assumptions`、`rationale`，并自动设置 `meta.simulation: true`。用药类厂家仅列当前产品时，审计项的 `regimen` 保存应用病种及年龄规则后的六项实际输出参数。内部情景不合并进患者原始字段，不改写 userid、疾病、人口学资料、过敏史、来源三列或源确认时间，不新增Excel列；最终文件内容不出现“模拟”，文件名和交付说明保留情景性质。真实记录模式设置 `allowSimulation: false`，禁止使用假设补全；缺少实际处方事实时要求补充。

## Payload

`records` 中每个元素严格为：

```json
{
  "userid": "原始userid",
  "combinedMedication": ["当前产品", "疾病治疗药1", "疾病治疗药2"],
  "prescriptionList": "药品1 ... + 药品2 ...",
  "surgeryName": ""
}
```

payload `meta` 必须包含非空 `companyName` 和 `consumableName`。当 `companyName` 精确等于 `商联医药(河南)有限公司（器械）` 且 `productType` 为 `器械` 时，`consumableName` 必须等于当前 `productName`，并且每条 `records[].prescriptionList` 处方清单不能包含当前产品名称；其他场景 `consumableName` 必须为空字符串。

用药清单 payload 每行字段为：`userid、drugName、displayName、specification、singleDose、frequency、medicationTime、treatmentDays、precautions`。`displayName` 只允许使用 profile 中显式配置的非空字符串；未配置时生成器回退为 `drugName`，不得自行猜测商品名。工作簿逐药明细仍按既有列输出，不新增展示名称列。

器械 payload 的每条 `medicationItems` 额外保留内部字段 `careStage: "postDischarge"`、`dischargeRationale`、`dischargeEvidence`；最后一项复制最终选中给药方案的 `evidence`，每条包含 `title`、`url`、`scope`。生成器逐患者检查所选药品及变体，工作簿构建器和最终验证器均检查上述字段，缺失或阶段不符时拒绝。提醒表“联合用药”、处方和逐药方案沿用同一批出院后康复用药，不新增Excel列。结构检查不代替临床来源核对，也不证明患者实际出院或已有相应医嘱。

用药方案“注意事项”逐药按“饮食禁忌、合并用药、用药观察、储存保存”四个方面生成。profile 的 `precautions` 推荐使用以上四个中文键组成的对象，也接受按同样顺序带四项标题的文本；每项须为非空字符串，缺项、重复标题或空内容停止。生成器按固定顺序格式化为 `饮食禁忌：…；合并用药：…；用药观察：…；储存保存：…`，写入 `medicationItems[].precautions` 和13列表格M列，不新增四列。`regimenVariants[].precautions` 如覆盖，须提供完整四项；年龄/性别/过敏史/AE追加说明归入“用药观察”。自动检索候选也必须有四项来源内容，不能以通用审核文案补齐。

各项均须依据实际药品、剂型的说明书/指南及患者资料核对，profile `evidence` 记录来源和支持范围，具体临床写作要求见临床生成规则“注意事项生成规则”。缺乏依据先补查，不把未知当作无风险，不编造忌口、相互作用、贮藏温度或开封期限。对象仅改善输入结构，不代表脚本自动验证了临床事实。

用药方案“注意事项”不得包含“需医师审核、药房核对”，也不得拆开写入“需医师审核”或“药房核对”，包括带 `**` 的加粗形式。此规则覆盖profile四项对象、格式化文本和个体化追加内容；生成器、构建器和最终验证器均拦截上述文案，发现后按药品依据重写对应内容，保留四项结构及具体临床安全信息。

用药方案“注意事项”不得出现“。；”“；；”“，。”等连续标点，包括仅隔空白的分隔标点。处理范围为中文 `。；，、！？：` 及英文 `.;,!?:`；保留小数、时间、成对括号和引号的正常写法。生成器去除每项首尾多余分隔标点，将正文内部连续分隔标点合并为最后一个，再以单个“；”连接四项；个体化及厂家来源追加说明执行相同清理。仅有标点、清理后为空的项目仍按空内容拒绝。构建器校验payload，最终验证器重读M列并拦截残留连续标点。

`medicationTime` 只显示 `HH:mm` 具体时间点，多次用中文顿号连接，例如 `06:00、14:00、22:00` 或 `06:00、22:00`，允许小时00–23、分钟00–59；禁止备注、时段文字和给药途径。生成器可将具体时点后的括号备注移到“饮食禁忌”（用餐要求）或“用药观察”（其他安全提示），输出只保留时点。无具体时点时先完善profile，脚本不猜测。构建器检查payload四项及时间格式；独立验证器重读K列时间和M列注意事项，检查格式且与payload逐字一致。

内部 `records[].combinedMedication` 按实际生成顺序列出全部 `drugName`，有几种就列几种。提醒表“联合用药”默认使用该列表；`meta.combinedMedicationSource=关联厂家用药` 时改为逐患者原样保留 `sourceCombinedMedication`。`patients[].medicationPlan` 仍按内部生成顺序列出全部“展示名称+每次用量”，使用中文顿号 `、` 连接，有几种就显示几种，例如：`双歧杆菌四联活菌片(思连康)1.0g、蒙脱石散3g、口服补液盐I5.125g、消旋卡多曲颗粒30mg`。

用药方案字段不得包含“用药草案：”、性别、年龄、疾病、过敏史、审核说明或注意事项等长文本。安全与审核内容继续保留在逐药 `precautions` 和 `records[].prescriptionList`，不得因简化展示字段而删除。

用药提醒的“用药方案”汇总字段不显示“（疼痛时）”“（恶心时）”“（便秘时）”“（按需服用）”等条件提示，兼容中英文括号；仅在拼接每次用量的展示文本时去除，不修改原始 `singleDose`、逐药明细、注意事项或处方中的启用条件。药名中的商品名括号及剂量换算括号保留。生成器、构建器和最终验证器执行相同展示规则。

用药 payload 的 `meta` 必须包含兼容默认值 `minimumCombinedMedicationCount: 3`、`minimumDiseaseMedicationCount: 2`、`minimumUniqueMedicationPlanCount`、`uniqueMedicationPlanCount` 和 `diseaseMedicationNamesByUserid`。生成器还必须写入 `minimumCombinedMedicationCountByUserid` 、`minimumDiseaseMedicationCountByUserid` 和 `medicationCountRationaleByUserid`，以记录每位患者所匹配方案的实际门槛和降低门槛依据。构建器和最终验证器必须使用这些患者级值；映射缺失时回退到 3/2 兼容默认。其中去重目标按 `ceil(患者数/100)` 计算，仅作为推荐优先级；去重依据为药品、规格、剂量、频次、时段和疗程的完整给药方案。`meta` 还应记录 `uniqueMedicationPlanPriority`、`uniqueMedicationPlanTargetMet` 和 `uniqueMedicationPlanShortfall`。构建器和最终验证器必须重算实际去重数并校验元数据一致性，但不得因未达成推荐目标而失败。`diseaseMedicationNamesByUserid` 逐 userid 记录从当前患者唯一 `diseasePlan.medicationGroups` 选出的药名；复溶液、稀释液等直接产品辅助品不计入该映射。药品产品必须位于 `combinedMedication` 首项，且必须满足当前患者方案的最低疾病治疗药数，不得用无关药品补足。

用药产品的每个 `diseasePlan` 可选声明 `minimumCombinedMedicationCount` 和 `minimumDiseaseMedicationCount`，二者必须满足 `minimumCombinedMedicationCount >= 1 + minimumDiseaseMedicationCount`。任一值低于默认值 3/2 时，必须提供非空 `medicationCountRationale`。器械采用上述按模式划分的数量规则，不加算器械本身。

当安全筛选后某个匹配疾病方案的疾病治疗药为 0 种时，生成器默认自动检索候选药；设置 `AUTO_MEDICATION_SEARCH=0` 可关闭。检索器只抓取 `nmpa.gov.cn`、`nhc.gov.cn`、`gov.cn`、`cma.org.cn`、`csu.org.cn` 等白名单来源页，不把搜索摘要、营销页或论坛作为依据。每个自动候选必须提供完整 `specification`、`singleDose`、`route`、`frequency`、`medicationTime` 和正整数 `treatmentDays`；候选字段不完整时仅记录在 `searchAudit` 并停止。`meta.searchAudit` 至少记录疾病方案、查询、来源 URL/标题、状态、候选数和错误信息；检索不能读取 13 列输入中的旧联合用药或用药方案文本。

`diseasePlan.medicationGroups[].alternatives[]` 中的每个疾病治疗候选药必须声明 `role: "diseaseTreatment"`、非空 `diseaseRationale`（疾病关联理由）和非空 `evidence`（药品依据）。生成器拒绝缺少这些字段的候选药，也拒绝把 `directProductAdjunct` 角色的复溶液或稀释液放入疾病治疗药组。

## 最终输出

Excel运行环境与跨平台依赖见 [workbook-runtime.md](workbook-runtime.md)。表格子技能可选；两个Excel流程自动选择artifact或portable后端，执行相同JS业务校验并独立重读最终文件。备用后端仅写静态清单值，不能声称完成公式重算或原生Excel截图检查；记录后端及Pillow预览来源，不降低userid、药品、时间、四项注意事项和不良反应规则。

- 手术名称仅填规范术式，不附加“（模拟候选）”，也不填“待确认”“适用性待核实”等不确定名称；依据不足时按已记录假设的情景规则补全，不能简单删掉限定语冒充事实。构建器和最终验证器拒绝不确定手术名称。
- 当 `meta.simulation: true` 时，两份最终文件名必须包含“模拟”，默认 `用药提醒_<产品名称>_模拟.xlsx`、`用药方案_<产品名称>_模拟.xlsx`；标题、表头、正文、单元格、工作表名、批注和备注不出现“模拟”字样。生成展示文案时直接写自然内容，不批量删除临床风险提示。构建器与最终验证器检查文件名和可见表格内容；内部 JSON 可保留模拟标记和假设。最终交付说明文件为AI生成情景数据。
- `用药提醒_<产品名称>.xlsx`：每个 userid 一行。用药提醒固定输出 18 列，G 列“既往过敏史”后依次为 H“用户类型”、I“来源任务ID”、J“来源月份”、K“手术名称”、L“耗材名称”，原联合用药及后续字段顺延至 M:R；标题合并范围、表格对象、格式和预览均覆盖 A:R。K 列逐行取对应 `records[].surgeryName`。当公司为 `商联医药(河南)有限公司（器械）` 且产品类型为器械时，L 列固定填写当前产品名称，否则留空。最终验证器核对实际 H:L 列与 payload 一致，并验证后续字段没有错位。
- `用药方案_<产品名称>.xlsx`：每个 userid 每个药品一行，以内部 `records[].combinedMedication` 和 `medicationItems` 为准；关联厂家来源的品种和顺序必须与源列一致，给药字段使用有依据的profile。用药方案固定输出 13 列，在“姓名”后增加“用户类型、来源任务ID、来源月份”，原逐药字段顺延；同一患者有多个药品时三项来源字段逐行重复并与 `patients[]` 一致。
- 验证文件和预览只留在任务工作目录，不交付给用户，除非用户要求。

## 不良反应清单契约

触发文案：`生成不良反应清单 依据文件：/absolute/path/月度患者清单.xlsx 产品：产品名称 服务周期：2026-08-01 至 2026-08-15`。`产品` 为必填规范名称，`服务周期` 必填；该工作流不要求产品类型。

### 服务周期与发生时间

- 将服务周期映射为生成脚本的必填参数 `--service-start YYYY-MM-DD` 和 `--service-end YYYY-MM-DD`。缺失时要求用户补充，不得根据激活日期或当前日期自动推断；非法日期或开始日晚于结束日时停止生成。
- `meta.servicePeriod` 必须包含 `{ "start": "2026-08-01", "end": "2026-08-15" }` 形式的日期字符串。北京时间开始日 `00:00:00` 和结束日 `23:59:59` 均包含在服务周期内，允许同一天及跨月周期。
- 每位目标患者的 `occurrenceTime` 必须严格晚于 `activateTime`，并按激活时段固定日期和窗口：激活时间早于 `12:00:00` 时为激活日期加1天的下午 `12:00:00` 至 `21:59:59`；激活时间等于或晚于 `12:00:00` 时为激活日期加2天的上午 `07:30:00` 至 `11:59:59`（北京时间，含两端）。使用 userid 哈希在对应半日窗口的整秒闭区间内确定性选择具体时间。目标日期或完整窗口超出服务周期时停止生成，不截断、不顺延、不跳过患者。
- 目标患者激活时间缺失、无效，或激活后在服务周期内没有可用整秒时停止生成，明确指出 userid 和原因；无可用时间时同时列出激活时间和服务周期。不得遗漏目标患者、改写激活时间或生成周期外时间。13列提醒表缺少患者标签和激活时间，不能用确认时间代替；要求补充符合月度契约的源表（患教列可省略）。
- 构建器与独立验证器均重新计算激活时段对应的目标日期、上午/下午窗口、服务周期边界及每条发生时间；验证器重新读取工作簿发生时间，核对与 payload 一致。校验报告使用 `occurrenceTimesFollowActivation`、`occurrenceTimesWithinServicePeriod`、`occurrenceTimesMatchActivationPeriodRule` 和 `servicePeriod`。

### 筛选范围

- 只输出患者标签严格等于 `轻度患者`、`中度患者` 或 `重度患者` 的患者。
- 其他标签患者不输出；筛选后保持原始输入顺序。
- userid 必须逐字符保留，不新增、遗漏、改写、补齐、转号或去重。

### Payload records

每个 `records` 元素至少包含以下六个字符串字段，前四项非空；处理结果/转归和备注缺少实际记录时使用空字符串：

```json
{
  "userid": "原始userid",
  "symptomDescription": "结合患者资料生成、不含当前产品信息的具体症状观察内容",
  "severityGrade": "中度",
  "treatmentMeasures": "与症状及严重程度相应的监测和就医建议",
  "treatmentOutcome": "",
  "remark": ""
}
```

payload 的 `meta.productName` 保存用户提供的产品名称。每条记录同时包含工作簿字段：`disease`、`occurrenceTime`、`discoveryMethod`、`medicationRelationship`、`manualIntervention`、`followupRecord`。

- `轻度患者` 映射为 `轻度` 和人工干预 `否`。
- `中度患者` 映射为 `中度` 和人工干预 `否`。
- `重度患者` 映射为 `重度` 和人工干预 `是`。
- `discoveryMethod` 只能为 `AI用药随访发现` 或 `患者自评反馈`。
- `occurrenceTime` 必须严格晚于对应患者 `activateTime`，符合激活时间对应的固定日期/半日窗口，并位于 `meta.servicePeriod` 指定的服务周期内。
- `followupRecord` 默认空字符串。
- severityGrade 是供人工审核的建议，不是最终系统等级。

### 不良反应工作簿

使用 `assets/adverse-reaction-template.xlsx`，保留11列表头：`序号、患者ID、疾病、不良反应发生时间、不良反应症状描述、不良反应严重程度分级、与用药关系分析、处理措施、处理结果/转归、是否触发人工干预、备注`。清除模板示例数据后按筛选结果写入；输出只包含目标标签患者。

症状描述不得包含当前产品信息（包括产品名称、商品名、规格等）；构建器和独立验证器必须拒绝症状描述中包含 `meta.productName` 的记录。轻度患者的“不良反应症状描述”“与用药关系分析”“处理措施”不得出现“人工核实”“人工复核”“人工确认”“人工审核”等人工核验措辞。所有严重程度的关系分析不得包含当前推广产品的正式名、商品名、简称、已知别名或产品回指文案，应使用“现有用药”“用药时间”等中性表达，且不得将用药与症状写成确定性因果关系。所有严重程度的症状描述、关系分析、处理措施、处理结果/转归和备注均不使用“待核对”“需核对”“待随访核实”“尚待确认”“尚不明确”“未提供”等核验占位文案。症状描述和处理措施可写观察项目、记录内容和评估建议，缺少症状事实时写“症状观察重点为……”；关系分析中“可能存在时间关联”“不能确认因果关系”等医学审慎判断保留。构建器和独立验证器检查五个文案字段，独立报告字段为 `narrativesExcludePendingVerificationWording`。不得虚构剂量、检查结果、确诊或已经发生的好转/痊愈，不得添加“结构化草案：”“人工审核草案：”等固定前缀。

处理结果/转归优先使用患者 JSON 的可选字符串 `patients[].treatmentOutcome` 中已记录的实际结果，备注优先使用可选字符串 `patients[].remark` 中的事实记录。缺失、null 或空白时默认系统演示自动补全并记录 simulatedFields，真实模式报错，禁止交付空值，不得用随访计划、推断或免责声明填充，不要求月度源 Excel 新增列。两列均禁止“是否出现”“有无”“可能好转”等不确定文案、“源表AE为‘否’”“原始Excel”“依据文件”等依赖文件说明和“非已证实事件”“尚未证实”等事件不确定说明；发现违规输入应报告 userid 和字段并停止，不删掉限定词后改成事实。实际记录如“休息后头晕减轻，复访时未再出现”或“处理后症状未缓解”可以保留。生成器、构建器和独立验证器通过 `scripts/adverse_reaction_factual_rules.json` 共用措辞规则。


## 洞察报告与患者调研访谈

这两项功能使用独立的服务数据输入契约，不套用用药流程的四键记录或不良反应流程的六字段记录。

- 洞察报告：月度患者清单、患者随访、症状自评、用药提醒四类必填，加可选不良反应清单（常用五表），无需补充健康管理方案或逐药清单；保留原6/7表兼容，按表头识别角色；输出 `患者洞察报告_<产品>_<YYYY-MM>.docx`。参见 [insight-report-workflow.md](insight-report-workflow.md)、[insight-report-schema.md](insight-report-schema.md)。
- 患者调研访谈：默认月度患者清单、患者随访、症状自评、用药提醒、不良反应清单五表；兼容旧版患者主表、健康管理方案、跟踪提醒、智能随访、症状自评、不良反应清单六表，不混合角色；没有不良反应证据时不能确定受访资格，必须补齐才能生成已完成访谈或情景访谈。默认已授权AI模拟访谈，无需人工确认，直接生成完整模拟问答，文件名含“模拟”；用户明确要求真实访谈或提纲时执行该模式。默认仅中度/高度/重度；是否轻度为是时允许轻度补足。电话随访输出1份记录明细，深度访谈输出分析与明细2份 Word。参见 [patient-interview-workflow.md](patient-interview-workflow.md)、[deep-interview-template-contract.md](deep-interview-template-contract.md)。
- 患者主表兼容当前18列月度表的“患者唯一标识→userid”“所属地区→地区”字段映射，ID值不改写；洞察明细按专用表头识别，访谈角色保持其单独契约。
- 13/14/15/16/17/18列“用药提醒”不等同于含体温监测次数、患者响应率的“跟踪提醒”；当前13列“用药方案”没有用药方案确认时间，不能代替任何需要带日期记录的角色；洞察月度模式按表头读取用药提醒表，以明确药名和确认时间进行登记统计，新增来源元数据、手术名称和耗材名称不改变其他字段含义，不套用旧跟踪提醒或逐药清单字段。缺少必填角色或日期时补充对应原始资料，不推测或补造统计字段。
- 新报告和访谈默认输出至患者主表同级目录；路径不可写时用独立任务输出目录并说明实际路径。重名附时间戳，不覆盖输入、模板或既有结果。JSON、图表、格式规范、预览及核验记录留在工作目录。
