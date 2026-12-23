"""Single source of truth for the '面向ks推荐' cross-category topic rules."""
import json
import re
import unicodedata

RULE_VERSION = 1
RECOMMENDATION_ID = "ks_recommendation"
RECOMMENDATION_LABEL = "面向ks推荐"
TOPIC_ORDER = ("哨向", "星际", "ABO")

def canonical(text):
    return unicodedata.normalize("NFKC", text or "").casefold()

def match_topics(title, description, category):
    """Return themed BG/GB matches; unknown relationship orientation is excluded."""
    content = canonical(f"{title or ''}\n{description or ''}")
    genre = canonical(category)
    disallowed = re.compile(r"耽美|百合|純愛|纯爱|无\s*cp|無\s*cp|bl\b|gl\b|女女|男男|双男主|雙男主|双女主|雙女主|男主\s*[x×]\s*男主|女主\s*[x×]\s*女主")
    if disallowed.search(genre):
        return ()
    # Explicit orientation information has priority over broad source categories.
    if re.search(r"(?i)(?<![a-z])(?:bl|gl)(?![a-z])|耽美|百合|無\s*cp|无\s*cp|雙男主|双男主|雙女主|双女主|男男(?:戀|恋|主角)|女女(?:戀|恋|主角)", content):
        return ()
    bg_category = bool(re.search(r"言情|婚戀|婚恋|甜寵|甜宠|女頻|女频|總裁豪門|总裁豪门|(?<![a-z])(?:bg|gb)(?![a-z])", genre))
    bg_roles = bool(re.search(
        r"男女主|女主.{0,80}男主|男主.{0,80}女主|女a男o|女攻男受|女上男下|女alpha.{0,20}男omega|男omega.{0,20}女alpha|(?<![a-z])(?:bg|gb)(?![a-z])",
        content))
    if not (bg_category or bg_roles):
        return ()

    sentinel = (bool(re.search(r"哨向|哨兵.{0,150}(?:向导|向導)|(?:向导|向導).{0,150}哨兵", content))
                or bool(re.search(r"(?:哨兵|向导|向導).{0,150}(?:精神体|精神體|精神图景|精神圖景|精神海)|(?:精神体|精神體|精神图景|精神圖景|精神海).{0,150}(?:哨兵|向导|向導)", content)))
    stellar = bool(re.search(r"星际|星際", content))
    if not stellar:
        stellar_signals = re.findall(r"星艦|星舰|機甲|机甲|蟲族|虫族|宇宙飛船|宇宙飞船|太空|星球|星系|聯邦|联邦", content)
        stellar = len(set(stellar_signals)) >= 2 and bool(re.search(r"星艦|星舰|機甲|机甲|蟲族|虫族|宇宙飛船|宇宙飞船|星球|星系", content))
    abo = bool(re.search(r"(?<![a-z])(?:abo|omegaverse)(?![a-z])", content))
    if re.search(r"abo(?:血型|血液|配血)", content):
        abo = False
    if not abo:
        abo = bool(re.search(r"女a男o|男o女a|女alpha.{0,30}男omega|男omega.{0,30}女alpha", content))
    if not abo:
        role = bool(re.search(r"(?<![a-z])(?:alpha|omega|beta)(?![a-z])", content))
        context = bool(re.search(r"信息素|訊息素|腺体|腺體|抑制剂|抑制劑|易感期|发情期|發情期|分化|标记|標記",content))
        abo = role and context
    if not abo:
        biological = set(re.findall(r"信息素|腺体|腺體|易感期|抑制剂|抑制劑|发情期|發情期",content))
        abo = len(biological) >= 2
    return tuple(topic for topic, present in zip(TOPIC_ORDER, (sentinel, stellar, abo)) if present)

def update_match(db, book_id, stamped):
    row = db.execute("SELECT title,description,category FROM books WHERE id=?", (book_id,)).fetchone()
    if not row:
        return ()
    topics = match_topics(row["title"], row["description"], row["category"])
    if topics:
        db.execute("""INSERT INTO recommendation_matches(book_id,topics,rule_version,matched_at)
          VALUES(?,?,?,?) ON CONFLICT(book_id) DO UPDATE SET
          topics=excluded.topics,rule_version=excluded.rule_version,matched_at=excluded.matched_at""",
          (book_id,json.dumps(topics,ensure_ascii=False),RULE_VERSION,stamped))
    else:
        db.execute("DELETE FROM recommendation_matches WHERE book_id=?", (book_id,))
        db.execute("DELETE FROM recommendation_outbox WHERE book_id=? AND state='pending'",(book_id,))
    return topics

def refresh_existing(db, stamped):
    state = db.execute("SELECT rules_version FROM recommendation_policy WHERE id=1").fetchone()
    if state and state["rules_version"] == RULE_VERSION:
        return 0
    ids=[row["id"] for row in db.execute("SELECT id FROM books")]
    for book_id in ids:
        update_match(db,book_id,stamped)
    db.execute("""INSERT INTO recommendation_policy(id,rules_version) VALUES(1,?)
      ON CONFLICT(id) DO UPDATE SET rules_version=excluded.rules_version""",(RULE_VERSION,))
    return len(ids)

def topics_for(db, book_id):
    row=db.execute("SELECT topics FROM recommendation_matches WHERE book_id=?",(book_id,)).fetchone()
    return json.loads(row["topics"]) if row else []
