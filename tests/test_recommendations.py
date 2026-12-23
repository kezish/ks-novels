"""Recommendations are cross-category; Bark sends exactly once per new book."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from catalog.recommendations import match_topics, refresh_existing
from catalog.store import init,connect,upsert,publish,append_active,books_for,now
from sources.base import Entry,Metadata
from notifications.outbox import deliver_recommendations
from notifications.bark import BarkRecommendations

class TopicRules(unittest.TestCase):
    def test_topic_groups_and_orientation(self):
        cases=[
            ("哨向甜宠", "女主是S级向导，男主是哨兵", "现代言情", ("哨向",)),
            ("向導文", "她的精神體是白狼，哨兵正在精神圖景中等待", "古代言情", ("哨向",)),
            ("联邦征途", "星舰与机甲降落，女主和男主对抗虫族", "科幻末世", ("星际",)),
            ("星際帝國", "和元帥結婚的那一年", "現代言情", ("星际",)),
            ("ABO女A男O", "信息素与腺体，女A男O的爱情故事", "现代言情", ("ABO",)),
            ("alpha romance", "Alpha遇到Omega，分化后标记了女主", "现代言情", ("ABO",)),
            ("ABO 星際哨向", "哨兵被向導的精神體安撫，女A男O", "现代言情",("哨向","星际","ABO")),
            ("哨兵向导", "双男主BL哨兵向导星际", "耽美纯爱",()),
            ("星际百合", "双女主在星际相爱", "百合",()),
            ("哨向", "无CP 星际哨向", "无CP向",()),
            ("精神力", "精神力觉醒，小孩精神体是一只猫", "现代言情",()),
            ("银河帝国", "帝国边境的女王", "现代言情",()),
            ("Alpha Beta", "ABO血型的实验来自Alpha Beta系数", "都市生活",()),
            ("新书", "女主穿越到星际星球与男主相爱", "都市生活",("星际",)),
        ]
        for title,desc,genre,want in cases:
            with self.subTest(title=title):
                self.assertEqual(match_topics(title,desc,genre),want)

class CatalogRecommendations(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.path=Path(self.dir.name)/"catalog.sqlite"
        init(self.path)
        self.today=now().date().isoformat()
    def tearDown(self):self.dir.cleanup()

    def add(self,i,title,desc,cat="现代言情"):
        e=Entry(str(i),f"https://www.ijjxsxzw.com/txt/{i}.html",title,"作者"+str(i),cat,self.today,"new_book")
        m=Metadata(title,e.author,cat,desc,self.today)
        with connect(self.path) as db:
            return upsert(db,"jiujiu",e,m,now().isoformat())

    def test_cross_category_and_once_per_book(self):
        bid=self.add(100,"星际哨向ABO","女主与男主在星际相遇；哨兵向导与ABO信息素腺体")
        normal=self.add(101,"普通言情","一段普通的校园故事")
        with connect(self.path) as db:
            self.assertEqual(json.loads(db.execute("SELECT topics FROM recommendation_matches WHERE book_id=?",(bid,)).fetchone()[0]),["哨向","星际","ABO"])
        self.assertTrue(publish(self.path,day=self.today))
        with connect(self.path) as db:
            outbox=db.execute("SELECT book_id,day,state FROM recommendation_outbox").fetchall()
            self.assertEqual(len(outbox),1)
            books=books_for(db,self.today)
            a=next(r for r in books if r["id"]==bid)
            self.assertEqual(a["category"],"现代言情")
            self.assertEqual(a["recommendation_topics"],["哨向","星际","ABO"])
            self.assertEqual(next(r for r in books if r["id"]==normal)["recommendation_topics"],[])
        class Fake:
            calls=[]
            def send_recommendation(self,**kw):self.calls.append(kw)
        provider=Fake()
        self.assertEqual(deliver_recommendations(self.path,"https://novels.mtschema.com",provider),1)
        self.assertEqual(provider.calls[0]["url"],f"https://novels.mtschema.com/daily/{self.today}?recommend=1&book={bid}")
        self.assertEqual(deliver_recommendations(self.path,"https://novels.mtschema.com",provider),0)
        self.assertEqual(len(provider.calls),1)

    def test_append_active_and_retry(self):
        self.assertTrue(publish(self.path,day=self.today))
        bid=self.add(200,"星际情缘","星际联邦女主遇男主")
        self.assertEqual(append_active(self.path),1)
        class Fails:
            def send_recommendation(self,**kw):raise ConnectionError("Bark unavailable")
        with self.assertRaises(ConnectionError):
            deliver_recommendations(self.path,"https://novels.mtschema.com",Fails())
        with connect(self.path) as db:
            row=db.execute("SELECT state,attempt_count FROM recommendation_outbox WHERE book_id=?",(bid,)).fetchone()
            self.assertEqual((row["state"],row["attempt_count"]),("pending",1))
        class Success:
            def send_recommendation(self,**kw):pass
        self.assertEqual(deliver_recommendations(self.path,"https://novels.mtschema.com",Success()),1)
        self.assertEqual(append_active(self.path),0)
        with connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recommendation_outbox").fetchone()[0],1)

    def test_policy_backfill(self):
        with connect(self.path) as db:
            db.execute("""INSERT INTO books(title,author,category,description,norm_title,norm_author,first_seen)
                         VALUES(?,?,?,?,?,?,?)""",("星际甜恋","原作者","现代言情","星际女主与男主","星际甜恋","原作者",now().isoformat()))
            self.assertEqual(refresh_existing(db,now().isoformat()),1)
            self.assertEqual(refresh_existing(db,now().isoformat()),0)
            self.assertEqual(db.execute("SELECT count(*) FROM recommendation_matches").fetchone()[0],1)

class BarkTests(unittest.TestCase):
    def test_http_payload_and_response(self):
        sender=BarkRecommendations("http://127.0.0.1:18881","FAKE_KEY")
        resp=MagicMock()
        resp.__enter__.return_value=resp
        resp.status=200
        resp.read.return_value=b'{"code":200}'
        with patch("notifications.bark.urlopen",return_value=resp) as call:
            sender.send_recommendation(title="星际恋歌",author="作者",topics=["星际"],day="2026-12-23",
                                       url="https://novels.mtschema.com/daily/2026-12-23?recommend=1")
        req=call.call_args.args[0]
        data=json.loads(req.data.decode("utf8"))
        self.assertEqual(data["device_key"],"FAKE_KEY")
        self.assertEqual(data["group"],"ks-novels")
        self.assertIn("面向ks推荐",data["title"])
        self.assertEqual(req.full_url,"http://127.0.0.1:18881/push")
        with self.assertRaises(ValueError):
            BarkRecommendations("https://api.day.app","FAKE_KEY")
        with self.assertRaises(ValueError):
            BarkRecommendations("http://evil.example:18881","FAKE_KEY")

    def test_runtime_credential(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"bark-device").write_text("FAKE_KEY\n")
            with patch.dict(os.environ,{"NOVELS_BARK_URL":"http://127.0.0.1:18881",
                                         "CREDENTIALS_DIRECTORY":d}):
                self.assertEqual(BarkRecommendations.from_environment().device_key,"FAKE_KEY")
            with patch.dict(os.environ,{"NOVELS_BARK_URL":""}):
                self.assertIsNone(BarkRecommendations.from_environment())
