import argparse
import fcntl
import os
from pathlib import Path
from .store import init,publish,append_active,connect
from .recommendations import refresh_existing
from .store import now
from .sync import sync

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['sync','publish','daily'])
    a=p.parse_args()
    data=Path(os.environ.get('NOVELS_DATA_DIR','/var/lib/novels-web'))
    data.mkdir(parents=True,exist_ok=True)
    db=data/'catalog.sqlite3'
    with (data/'catalog-sync.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return run(a.action,db)

def run(action,db):
    init(db)
    if action in ('sync','daily','publish'):
        with connect(db) as conn:
            indexed=refresh_existing(conn,now().isoformat())
        if indexed:
            print('Recommendation index refreshed:',indexed,flush=True)
    if action in ('sync','daily'):
        results=sync(db)
        for r in results: print(*r,flush=True)
    else: results=[]
    if action in ('publish','daily'):
        published=publish(db)
        print('Published:',published,flush=True)
    else:
        published=False
    if action=='sync' or (action=='daily' and not published):
        print('Appended:',append_active(db),flush=True)
    push_failed=False
    try:
        from notifications.bark import BarkRecommendations
        from notifications.outbox import deliver_recommendations
        provider=BarkRecommendations.from_environment()
        sent=deliver_recommendations(db,os.environ.get('NOVELS_ORIGIN',
                              'https://novels.mtschema.com'),provider)
        if sent:
            print('Recommendation alerts sent:',sent,flush=True)
    except Exception as exc:
        print('Recommendation notification delivery failed:',str(exc),flush=True)
        push_failed=True
    return int(any(not r[2] for r in results) or push_failed)
if __name__=='__main__': raise SystemExit(main())
