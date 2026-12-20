"""在线增量扩充个人NBA表；保留已有主键行与用户修改，导入前保存JSON快照。"""
from pathlib import Path
from datetime import datetime
import json
from geocore_adapter import GeoCoreAdapter
from enriched_seed import expanded_dataset


def enrich():
    db=GeoCoreAdapter();before=db.snapshot();root=Path(__file__).resolve().parent
    out=root/'versions'/('enrich_'+datetime.now().strftime('%Y%m%d_%H%M%S'));out.mkdir(parents=True)
    (out/'before.json').write_text(json.dumps(before,ensure_ascii=False,indent=2),encoding='utf-8')
    report={}
    for table,rows in expanded_dataset().items():
        ids={r['id'] for r in before[table]};count=0
        for row in rows:
            if row['id'] not in ids:
                db.mutate(table,'insert',row);ids.add(row['id']);count+=1
        report[table]={'added':count,'total':len(ids)}
        print(table,report[table],flush=True)
    (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('TOTAL',sum(t['total'] for t in report.values()))


if __name__=='__main__':enrich()
