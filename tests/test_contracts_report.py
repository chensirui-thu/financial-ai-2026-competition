"""tests/test_contracts_report.py — report.py 契约自检（由 2026-09-15 会话生成）

运行：venv/Scripts/python.exe tests/test_contracts_report.py（exit 0 = 全过）
与 L0/ 各文件的当日自检同源，模块3 可改造为 pytest 用例。
包位置：项目/L0/（2026-09-15 由 contracts/ 更名，import 名 L0）。
"""

import sys, json, traceback, os
# 相对路径推导（可移植：任何用户名/任何盘符下，只要目录结构不变即可运行）
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "项目"))
from datetime import date, datetime
from L0 import Chapter, Report, ReportBundle, EventCard, Claim, Evidence, ShockVector

results = []
def chk(name, fn):
    try:
        fn(); results.append(('PASS', name))
    except Exception as e:
        results.append(('FAIL', f'{name}: {type(e).__name__}: {str(e)[:120]}'))

TITLES = {1:'事件摘要与核心结论',2:'冲击定位与图谱视图',3:'三维传导路径',4:'量化测算',
          5:'企业影响评估',6:'反方观点与风险',7:'适用边界声明',8:'证据清单与数据缺口'}

def mk_ch(no, **kw):
    return Chapter(no=no, title=TITLES[no], **kw)

def mk_report(**kw):
    base = dict(event_id='EV001', title='能耗国标对光伏产业链影响分析',
                overall_conclusion='硅料环节供给收缩，一体化企业更耐冲击（置信度：中）',
                chapters=[mk_ch(i, claims=[Claim(id=f'CL{i:03d}', text=f'第{i}章陈述', claim_type='fact', evidence_ids=['E001'], step='S7')]) for i in range(1,9)],
                generated_at=datetime(2026, 9, 15, 19, 0))
    base.update(kw)
    return Report(**base)

def ok_report():
    r = mk_report()
    assert len(r.chapters) == 8
    Report(**json.loads(r.model_dump_json()))
chk('Report 八章合法+roundtrip', ok_report)

def seven_chapters():
    try:
        mk_report(chapters=[mk_ch(i, claims=[]) for i in range(1,8)])
        raise AssertionError('should reject')
    except ValueError: pass
chk('七章被拒（必须恰好 8）', seven_chapters)

def dup_no():
    try:
        cs = [mk_ch(i, claims=[]) for i in range(1,9)]
        cs[0] = mk_ch(7, claims=[])  # 两个第7章，缺第1章
        mk_report(chapters=cs)
        raise AssertionError('should reject')
    except ValueError: pass
chk('章号重复/缺失被拒', dup_no)

def bad_title():
    try:
        Chapter(no=3, title='随便取的名字', claims=[])
        raise AssertionError('should reject')
    except ValueError: pass
chk('章标题与固定名不符被拒', bad_title)

def bad_event_ref():
    try:
        mk_report(event_id='SH001')
        raise AssertionError('should reject')
    except ValueError: pass
chk('event_id 非 EV 前缀被拒', bad_event_ref)

def mk_bundle(ev_id='EV001', failed=None):
    ev = EventCard(id=ev_id, title='t', event_type='政策发布', description='d',
                   occurred_at=date(2026,8,1), announced_at=date(2026,7,15),
                   domain='pv', scope='全国', certainty='enforced',
                   reversibility='low', source_ids=['E001'])
    e = Evidence(id='E001', source_type='A', source_title='公告', locator='f#1',
                 as_of=date(2026,7,15), caliber='not_applicable', quote='原文',
                 retrieved_at=datetime(2026,9,15,10,0))
    return ReportBundle(report=mk_report(), event_card=ev, shock_vectors=[],
                        evidences=[e], conduction=[], quant_results=[],
                        failed_checks=failed or [], trace_file='runs/demo/trace.jsonl')

def ok_bundle():
    b = mk_bundle()
    ReportBundle(**json.loads(b.model_dump_json()))
chk('ReportBundle 合法+roundtrip', ok_bundle)

def bundle_mismatch():
    try:
        mk_bundle(ev_id='EV002')
        raise AssertionError('should reject')
    except ValueError: pass
chk('Bundle 事件不一致被拒', bundle_mismatch)

def bundle_with_failures():
    b = mk_bundle(failed=['口径一致性：S5 测算混用完全成本与现金成本'])
    assert len(b.failed_checks) == 1
chk('failed_checks 如实承载未通过项', bundle_with_failures)

def full_chain_smoke():
    b = mk_bundle()
    assert b.report.chapters[5].title == '反方观点与风险'
    assert b.evidences[0].source_type == 'A'
chk('跨契约引用冒烟（Report→Chapter→Evidence）', full_chain_smoke)

fails = [n for s, n in results if s == 'FAIL']
for s, n in results:
    print(s, n)
print('TOTAL:', len(results), 'FAIL:', len(fails))
sys.exit(1 if fails else 0)
