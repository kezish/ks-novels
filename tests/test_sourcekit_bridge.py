import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
import sourcekit_bridge as b

class BridgeTests(unittest.TestCase):
    def test_urls(self):
        with patch.object(b,"BIN","/fake"):
            self.assertEqual(b.normalize_external("https://czbooks.net/n/abc#top"),"https://czbooks.net/n/abc")
            self.assertEqual(b.normalize_external("https://www.biquge5.com/123/"),"https://www.biquge5.com/123/")
            for url in ("https://evil.example/n/abc","https://czbooks.net/n/abc/def","https://czbooks.net@evil.example/n/abc","https://www.biquge5.com/123/4.html"):
                with self.assertRaises(ValueError):b.normalize_external(url)
    def test_commands(self):
        with patch.object(b,"BIN","/fake"),patch.object(b,"USE_52",False):
            self.assertIsNone(b.command("https://www.52shuku.net/gl/test.html",Path("/out"),Path("/data")))
            self.assertEqual(b.command("https://czbooks.net/n/abc",Path("/out"),Path("/data"))[:2],["/fake","download"])
    def test_search(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fake"
            p.write_text('#!/bin/sh\nprintf \'%s\' \'{"results":[{"site":"sk_biquge5","title":"test","author":"author","book_url":"https://www.biquge5.com/123/"},{"site":"sk_biquge5","book_url":"https://evil.example/"}],"statuses":{"sk_biquge5":{"state":"completed","count":1},"sk_czbooks":{"state":"blocked"}}}\'\n')
            p.chmod(0o700)
            with patch.object(b,"BIN",str(p)):
                result=asyncio.run(b.search("test",["sk_biquge5","sk_czbooks"]))
                self.assertEqual(len(result["results"]),1)
                self.assertEqual(result["statuses"]["sk_czbooks"]["state"],"blocked")

    def test_catalog_search(self):
        from catalog.store import init,connect,upsert
        from sources.base import Entry,Metadata
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"catalog.sqlite3"
            init(path)
            entry=Entry("123","https://www.ijjxsxzw.com/txt/123.html","合成小说","合成作者","言情","2026-11-24","latest_upload")
            meta=Metadata("合成小说","合成作者","言情","合成简介","2026-11-24")
            with connect(path) as db:
                upsert(db,"jiujiu",entry,meta,"2026-11-24")
            with patch.object(b,"BIN","/fake"):
                result=asyncio.run(b.search("合成作者",["sk_jiujiu"],path))
            self.assertEqual(result["statuses"]["sk_jiujiu"]["state"],"catalog")
            self.assertEqual(len(result["results"]),1)
            self.assertTrue(result["results"][0]["direct_url"].startswith("/api/books/"))
            self.assertEqual(b.search_catalog("%",path),[])

    def test_cursor_forwarding_and_invalid_page(self):
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fake"
            p.write_text("""#!/bin/sh
test "$1" = search && test "$2" = --sites && test "$3" = sk_biquge5 && test "$4" = --cursors && test "$5" = '{"sk_biquge5": 4}' && test "$6" = -- && test "$7" = 'test' || exit 9
printf '%s' '{"results":[{"site":"sk_biquge5","title":"合成","author":"作者","book_url":"https://www.biquge5.com/123/"}],"statuses":{"sk_biquge5":{"state":"completed","count":1,"pages":3,"next_page":7}}}'
""")
            p.chmod(0o700)
            with patch.object(b,"BIN",str(p)):
                r=asyncio.run(b.search("test",["sk_biquge5"],cursors={"sk_biquge5":4}))
                self.assertEqual(r["statuses"]["sk_biquge5"]["next_page"],7)
                with self.assertRaises(HTTPException):
                    asyncio.run(b.search("test",["sk_biquge5"],cursors={"sk_biquge5":0}))

    def test_catalog_pagination(self):
        from catalog.store import init,connect,upsert
        from sources.base import Entry,Metadata
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"catalog.sqlite3"
            init(path)
            with connect(path) as db:
                for i in range(101):
                    e=Entry(str(i),f"https://www.ijjxsxzw.com/txt/{i}.html",f"合成小说{i}","合成作者","言情","2026-11-24","latest_upload")
                    upsert(db,"jiujiu",e,Metadata(e.title,e.author,e.category,"合成简介",e.uploaded),"2026-11-24")
            with patch.object(b,"BIN","/fake"):
                a=asyncio.run(b.search("合成作者",["sk_jiujiu"],path))
                c=asyncio.run(b.search("合成作者",["sk_jiujiu"],path,{"sk_jiujiu":2}))
            self.assertEqual(len(a["results"]),100)
            self.assertEqual(a["statuses"]["sk_jiujiu"]["next_page"],2)
            self.assertEqual(len(c["results"]),1)
            self.assertIsNone(c["statuses"]["sk_jiujiu"]["next_page"])
            self.assertNotIn(c["results"][0]["book_url"],{x["book_url"] for x in a["results"]})

    def test_category_filter_and_order(self):
        from fastapi import HTTPException
        from unittest.mock import AsyncMock
        rows=[{"site":"sk_shuku52","category":"GL百合","published":"2026-01-01","title":"old"},
              {"site":"sk_shuku52","category":"GL百合","published":"2026-11-24","title":"new"}]
        mock=AsyncMock(return_value={"results":rows,"statuses":{"sk_shuku52":{"state":"completed","count":2,"next_page":4}}})
        with patch.object(b,"BIN","/fake"),patch.object(b,"search_live",mock),             patch.object(b.ixdzs.SEARCHER,"search",
                          return_value=([],{"state":"completed","count":0,"next_page":None})):
            r=asyncio.run(b.search("重生",list(b.ALL_SITES),category="gl",order="newest"))
            self.assertEqual([x["title"] for x in r["results"]],["new","old"])
            self.assertEqual(r["statuses"]["sk_czbooks"]["state"],"unsupported")
            self.assertEqual(r["statuses"]["sk_jiujiu"]["state"],"unsupported")
            mock.assert_awaited_once_with("重生",["sk_shuku52"],{},"gl","newest")
            with self.assertRaises(HTTPException):
                asyncio.run(b.search("重生",["sk_shuku52"],category="anything"))
            with self.assertRaises(HTTPException):
                asyncio.run(b.search("重生",["sk_shuku52"],order="anything"))

    def test_catalog_orientation_and_native_order(self):
        from catalog.store import init,connect,upsert
        from sources.base import Entry,Metadata
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"catalog.sqlite3";init(path)
            with connect(path) as db:
                for i,cat,day in [(1,"无CP向","2026-01-01"),(2,"现代言情","2026-11-23"),(3,"无CP向","2026-11-24")]:
                    e=Entry(str(i),f"https://www.ijjxsxzw.com/txt/{i}.html",f"重生小说{i}","作者",cat,day,"latest_upload")
                    upsert(db,"jiujiu",e,Metadata(e.title,e.author,cat,"合成简介",day),"2026-11-24")
            with patch.object(b,"BIN","/fake"),patch.object(
                b.ixdzs.SEARCHER,"search",return_value=([],{"state":"completed","count":0,"next_page":None})):
                r=asyncio.run(b.search("重生",list(b.ALL_SITES),path,category="ncp",order="newest"))
                self.assertEqual([x["published"] for x in r["results"]],["2026-11-24","2026-01-01"])
                self.assertEqual(r["statuses"]["sk_shuku52"]["state"],"unsupported")
                self.assertTrue(all(x["category"]=="无CP向" for x in r["results"]))
                a=asyncio.run(b.search("重生",["sk_jiujiu"],path,category="ncp",order="oldest"))
                self.assertEqual([x["published"] for x in a["results"]],["2026-01-01","2026-11-24"])
