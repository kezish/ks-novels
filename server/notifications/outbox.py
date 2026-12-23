from .base import NotificationProvider
from catalog.store import connect
from urllib.parse import urljoin

def deliver(path, origin: str, provider: NotificationProvider | None = None):
    if provider is None:
        return 0
    with connect(path) as db:
        rows=db.execute("""SELECT o.day,e.partial,count(i.book_id) AS count FROM notification_outbox o
            JOIN editions e ON o.day=e.day LEFT JOIN edition_items i ON i.day=e.day
            WHERE o.state='pending' GROUP BY o.day ORDER BY o.day""").fetchall()
    sent=0
    for r in rows:
        provider.send(edition_day=r['day'],edition_url=urljoin(origin,'/daily/'+r['day']),count=r['count'],partial=bool(r['partial']))
        with connect(path) as db:
            db.execute("UPDATE notification_outbox SET state='sent' WHERE day=? AND state='pending'",(r['day'],))
        sent+=1
    return sent


def deliver_recommendations(path, origin, provider=None, limit=40):
    """At-least-once delivery of once-per-book alerts, with durable pending state."""
    if provider is None:
        return 0
    from urllib.parse import urlencode
    import json
    from catalog.store import now
    with connect(path) as db:
        rows=db.execute("""SELECT o.book_id,o.day,b.title,b.author,m.topics
          FROM recommendation_outbox o
          JOIN books b ON b.id=o.book_id
          JOIN recommendation_matches m ON m.book_id=o.book_id
          WHERE o.state='pending' ORDER BY o.day,o.book_id LIMIT ?""",(limit,)).fetchall()
    sent=0
    for row in rows:
        target=urljoin(origin,"/daily/"+row["day"])+"?"+urlencode({"recommend":"1","book":row["book_id"]})
        try:
            provider.send_recommendation(title=row["title"],author=row["author"],
                                         topics=json.loads(row["topics"]),
                                         day=row["day"],url=target)
        except Exception as exc:
            with connect(path) as db:
                db.execute("""UPDATE recommendation_outbox
                  SET attempt_count=attempt_count+1,last_error=?
                  WHERE book_id=? AND state='pending'""",(str(exc)[:350],row["book_id"]))
            raise
        with connect(path) as db:
            db.execute("""UPDATE recommendation_outbox
              SET state='sent',sent_at=?,attempt_count=attempt_count+1,last_error=''
              WHERE book_id=? AND state='pending'""",(now().isoformat(),row["book_id"]))
        sent+=1
    return sent
