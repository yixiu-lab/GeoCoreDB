"""Create schema only. Existing files are never deleted or reseeded."""
from __future__ import annotations
import argparse
from pathlib import Path
import server


def main():
    parser=argparse.ArgumentParser(description='初始化 22 表空库框架，不插入业务数据')
    parser.add_argument('--db', default=server.DB_PATH)
    args=parser.parse_args()
    server.DB_PATH=str(Path(args.db).resolve())
    eng=server.get_db()
    try:
        counts={t:len(eng.get_table_rows(t)) for t in eng.catalog.tables}
        print('Database:',server.DB_PATH)
        print('Tables:',len(counts),'Views:',len(eng.catalog.views),'Sequences:',len(eng.catalog.sequences))
        print('Business rows:',sum(counts.values()))
        if any(counts.values()):
            print('Existing business rows preserved; use --db with a new path for an empty framework.')
    finally:
        eng.close()
        server.db=None


if __name__=='__main__': main()
