import json
from pathlib import Path
import unittest

from docx import Document
import test_monthly_insight as monthly
import test_portable_workbooks as portable
from test_extract_insight_sources import write_book
from test_disease_specific_plans import discharge_medication, group, profile
from test_extract_patients import write_workbook
from extract_patients import REMINDER_SOURCE_HEADERS


class DocumentWorkflowsTest(unittest.TestCase):
    run_script = portable.PortableWorkbookTest.run_script
    write_json = portable.PortableWorkbookTest.write_json
    monthly_payload = portable.PortableWorkbookTest.monthly_payload

    def setUp(self):
        portable.PortableWorkbookTest.setUp(self)

    def workflow(self, *args):
        return json.loads(self.run_script('run_workflow.py', *args, '--work-dir', self.root).stdout)

    def test_adverse_default_and_actual(self):
        self.monthly_payload()
        args = ['adverse', '--source', self.root/'月度患者清单19列.xlsx', '--product', '测试产品',
                '--start', '2026-10-01', '--end', '2026-10-31']
        result = self.workflow(*args)
        self.assertEqual(result['simulatedCount'], 3)
        self.assertIn('_模拟.xlsx', result['outputs'][0])
        error = self.run_script('run_workflow.py', *args, '--actual', '--work-dir', self.root, success=False)
        self.assertIn('treatmentOutcome', error.stderr)

    def test_device_draft_to_pair(self):
        source = self.root/'device.xlsx'
        write_workbook(source, REMINDER_SOURCE_HEADERS, [[1,'u1','测试患者','女',42,'测试疾病','无','','','','',
                                                       '2026-11-01 10:20:30','','','','否']])
        patients, draft = self.root/'patients.json', self.root/'draft.json'
        extracted = self.run_script('extract_patients.py', '--source', source, '--output', patients, '--profile-draft', draft,
                        '--company', '测试公司', '--product', '测试器械', '--product-type', '器械')
        tasks = json.loads(extracted.stdout)['researchTasks']['deviceResearch']
        self.assertEqual([(p['disease'], p['count']) for p in tasks['plans']], [('测试疾病', 1)])
        pending = self.run_script('generate_payload.py', '--patients', patients, '--profile', draft,
                                  '--output', self.root/'payload.json', '--workbooks-dir', self.root, success=False)
        self.assertIn('器械待继续查证', pending.stderr)
        self.assertIn('术式情景', pending.stderr)
        self.assertFalse((self.root/'payload.json').exists())
        spec = json.loads(draft.read_text())
        self.assertNotIn('baseMedication', spec)
        spec['evidence'] = profile([])['evidence']
        spec['simulatedSurgeryRules'][0].update(surgeryName='测试术式', assumptions=['测试条件'], rationale='测试理由')
        plan = spec['diseasePlans'][0]
        plan.update(evidence=spec['evidence'], medicationScenario=dict(assumptions=['测试条件'], rationale='测试理由'),
                    medicationGroups=[group('g1', [discharge_medication('测试药1')])])
        self.write_json('draft.json', spec)
        result = json.loads(self.run_script('generate_payload.py', '--patients', patients, '--profile', draft,
                            '--output', self.root/'payload.json', '--workbooks-dir', self.root).stdout)
        self.assertEqual(len(result['outputs']), 2)
        self.assertEqual(result['matchedByDisease'], {'测试疾病': 1})
        self.assertEqual(result['medicationCountDistribution'], {'1': 1})
        self.assertEqual(json.loads(Path(result['verification']).read_text())['status'], 'passed')

    def test_insight_without_optional_table(self):
        monthly.MonthlyInsightTest.setUp(self)
        req = self.root/'request.txt'
        req.write_text('生成洞察报告\n产品：产品甲\n服务周期：2026-04-01 至 2026-04-30\n依据以下文件：\n'+'\n'.join(self.paths[:4]))
        result = self.workflow('report', '--input', req)
        self.assertEqual(result['count'], 2)
        self.assertTrue(json.loads(Path(result['verification']).read_text())['valid'])

    def test_interviews_and_bad_reference(self):
        monthly.MonthlyInsightTest.setUp(self)
        write_book(Path(self.paths[3]), ['userid','联合用药','用药方案确认时间','用药方案','用药周期','方案链接'],
                   [['001','产品甲','2026-04-01','产品甲','7天','禁止带入访谈']])
        write_book(Path(self.paths[0]), ['userid','姓名','性别','年龄','地区','疾病'], [['001','测试甲','女',60,'江苏','疾病甲']])
        req = self.root/'request.txt'
        for method, count in [('电话随访',1), ('深度访谈',2)]:
            req.write_text(f'生成患者调研访谈\n产品：产品甲\n调研时间：2026-04\n调研方式：{method}\n调研数量：1\n依据以下文件：\n'+'\n'.join(self.paths))
            path = Path(self.workflow('report', '--input', req)['content'])
            sources = json.loads((path.parent/'interview-sources.json').read_text())
            self.assertNotIn('方案链接', sources['selectedPatients'][0]['evidence']['medicationReminders'][0])
            content = json.loads(path.read_text())
            row = content['records'][0]
            row.update(date='2026-04-20', summary='测试摘要')
            for i, pair in enumerate(row['rounds']):
                pair.update(question=f'问题{i}',answer=f'本批回答{i}')
            if count == 2:
                for i, item in enumerate(content['findings']):
                    item.update(title=f'主题{i}',observation='测试观察',analysis='测试分析', references=[dict(userid='001',round=i+1)])
                content['suggestions'] = ['无']
            path.write_text(json.dumps(content))
            result = self.workflow('interview', '--content', path)
            self.assertEqual(len(result['outputs']), count)
            self.assertEqual(Document(result['outputs'][-1]).tables[1].cell(2,1).text, '001')
            if count == 2:
                self.assertIn('本批回答2', ''.join(p.text for p in Document(result['outputs'][0]).paragraphs))
                content['findings'][0]['references'][0]['round'] = 99
                path.write_text(json.dumps(content))
                error = self.run_script('run_workflow.py','interview','--content',path,'--work-dir',self.root,success=False)
                self.assertIn('引语定位失败',error.stderr)
