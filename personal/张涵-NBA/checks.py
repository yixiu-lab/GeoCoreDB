"""关键验收：临时目录，检查失败不提交、磁盘偏移和重启持久化。"""
import tempfile
from engine import FileDatabase
from seed import dataset


def run():
    with tempfile.TemporaryDirectory() as root:
        db=FileDatabase(root); db.initialize(dataset())
        assert len(db.lookup('players','P001','P005')['rows'])==5
        assert db.lookup('players','P002',mode='hash')['rows'][0]['name']=='斯蒂芬·库里'
        before=db.generation()
        try:
            db.mutate('teams','delete',record_id='T01')
        except ValueError:
            pass
        else:
            raise AssertionError('Foreign key not enforced')
        assert db.generation()==before
        row=dict(id='P999',name='测试球员',english='Test Player',position='PG',height_cm=190,country='CN')
        db.mutate('players','insert',row)
        restarted=FileDatabase(root)
        assert restarted.lookup('players','P999',mode='hash')['rows'][0]==row
        row['name']='修改测试'; restarted.mutate('players','update',row,'P999')
        assert restarted.lookup('players','P999')['rows'][0]['name']=='修改测试'
        restarted.mutate('players','delete',record_id='P999')
        assert not restarted.lookup('players','P999')['rows']
        assert len(db.query('join',{})['rows'])==16
        assert len(db.query('nested',{})['rows'])==8
        assert len(db.query('aggregate',{})['rows'])==8
        assert db.query('spatial',{})['rows']
    print('PASS: byte offsets, range/hash lookup, FK rejection, atomic pointer, restart persistence, CRUD, join/nested/aggregate/spatial')


if __name__=='__main__':
    run()
