"""Regression tests for the ixdzs search, daily feed and UTF-8 export."""
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from sources import ixdzs
from sources import ixdzs_download as downloader
from sources.base import Entry
from sources.registry import registry

SAMPLE = "https://ixdzs.tw/read/665390/"


def sitemap(n=2):
    return ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' +
            ''.join(f'<url><loc>https://ixdzs.tw/read/{i}/</loc><lastmod>2026-12-23</lastmod></url>'
                    for i in range(1, n+1)) + '</urlset>')


def detail():
    return '''<h1>测试小說</h1>
    <div class="n-text"><a class="bauthor" href="/author/example">測試作者</a>
      <a class="nsort" href="/sort/8/">耽美純愛</a></div>
    <p id="intro">第一段<br/>第二段</p>
    <script type="application/ld+json">{"@type":"Book","datePublished":"2026-12-22T01:02:03+08:00"}</script>'''


def search_page(next_page=True):
    tail = '<a href="/bsearch?q=%E9%87%8D%E7%94%9F&amp;page=2">2</a>' if next_page else ''
    return '''<h1>搜索結果</h1><ul class="u-list"><li class="burl">
    <h3 class="bname"><a href="/read/665390/">重生測試</a></h3>
    <span class="bauthor"><a href="/author/x">測試作者</a></span>
    </li></ul>''' + tail


def archive(text, codec="gb18030", name="內文.txt"):
    data=BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr(name, text.encode(codec))
    return data.getvalue()


class SourceTests(unittest.TestCase):
    def test_bridge_search_detail_and_download(self):
        import sourcekit_bridge as b
        import search_details as d
        from unittest.mock import patch
        self.assertIn(ixdzs.SITE, b.ALL_SITES)
        with patch.object(b, "BIN", "/fake"):
            self.assertEqual(b.classify(SAMPLE), ixdzs.SITE)
            self.assertEqual(b.normalize_external(SAMPLE + "#section"), SAMPLE)
            command=b.command(SAMPLE,Path("/out"),Path("/data"))
            self.assertEqual(command[1].split("/")[-1], "ixdzs_download_cli.py")
            self.assertEqual(command[2], SAMPLE)
            self.assertEqual(d.identity(ixdzs.SITE,SAMPLE),(ixdzs.SOURCE,"665390",SAMPLE))
            with patch.object(ixdzs.SEARCHER,"search",
                   return_value=([{"site":ixdzs.SITE,"book_url":SAMPLE,"title":"測試"}],
                                 {"state":"completed","next_page":2,"count":1})):
                result=__import__("asyncio").run(b.search("重生",[ixdzs.SITE]))
                self.assertEqual(len(result["results"]),1)
                self.assertEqual(result["statuses"][ixdzs.SITE]["next_page"],2)

    def test_queued_download_cli_import_without_pythonpath(self):
        """Reproduce the exact queue invocation, not an in-process import."""
        import os
        import subprocess
        import sys
        import sourcekit_bridge as bridge
        with tempfile.TemporaryDirectory() as work:
            cmd=bridge.command(SAMPLE,Path(work)/"books",Path(work)/"data")
            self.assertEqual(cmd[1].split("/")[-1],"ixdzs_download_cli.py")
            result=subprocess.run([*cmd[:2],"--help"],cwd=work,env={
                key:value for key,value in os.environ.items() if key!="PYTHONPATH"},
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("--output-dir",result.stdout)

    def test_url_safety_and_registry(self):
        self.assertIn("ixdzs", registry())
        self.assertEqual(ixdzs.book_url(SAMPLE), SAMPLE)
        for url in ("http://ixdzs.tw/read/1/", "https://evil.example/read/1/",
                    "https://ixdzs.tw@evil.example/read/1/", "https://ixdzs.tw/read/1/?abc=x",
                    "https://ixdzs.tw/read/1/p1.html", "https://ixdzs.tw/down?id=1&type=zip"):
            with self.assertRaises(ValueError):
                ixdzs.book_url(url)

    def test_sitemap_pagination_and_date(self):
        entries=ixdzs.parse_newbooks(sitemap(90))
        self.assertEqual(len(entries),90)
        adapter=ixdzs.Ixdzs()
        with patch.object(adapter.http,"get",return_value=sitemap(90)) as get:
            a,more=adapter.page("new_book",0)
            self.assertEqual(len(a),ixdzs.PAGE_SIZE)
            self.assertTrue(more)
            b,more=adapter.page("new_book",2)
            self.assertEqual(len(b),10)
            self.assertFalse(more)
            get.assert_called_once()
        with self.assertRaises(ValueError):
            ixdzs.parse_newbooks(sitemap(1).replace("2026-12-23","invalid"))
        with self.assertRaises(ValueError):
            ixdzs.parse_newbooks(sitemap(2).replace("/read/2/", "/read/1/"))

    def test_metadata_uses_upload_date(self):
        e=Entry("665390",SAMPLE,"","","","2026-12-23","new_book")
        meta=ixdzs.parse_detail(detail(),e)
        self.assertEqual(meta.title,"测试小說")
        self.assertEqual(meta.author,"測試作者")
        self.assertEqual(meta.category,"耽美純愛")
        self.assertEqual(meta.description,"第一段\n第二段")
        self.assertEqual(meta.uploaded,"2026-12-22")
        with self.assertRaises(ValueError):
            ixdzs.parse_detail("<h1>測試</h1>",e)

    def test_search_paging(self):
        rows,more=ixdzs.parse_results(search_page(),"重生",1)
        self.assertEqual(rows[0]["book_url"],SAMPLE)
        self.assertEqual(rows[0]["author"],"測試作者")
        self.assertTrue(more)
        self.assertFalse(ixdzs.parse_results(search_page(False),"重生",1)[1])
        with patch.object(ixdzs.SEARCHER.http,"get",return_value=search_page()):
            result,status=ixdzs.SEARCHER.search("重生")
            self.assertEqual(len(result),1)
            self.assertEqual(status["next_page"],2)

    def test_zip_gb18030_and_utf8(self):
        sample="『測試小說』\r\n第1章\r\n繁體內容。"
        for codec in ("gb18030", "utf-8-sig"):
            value=downloader.extract_txt(archive(sample,codec),convert=lambda s:s)
            self.assertEqual(value.decode("utf8"),sample.replace("\r\n","\n"))
        with tempfile.TemporaryDirectory() as tmp:
            result=downloader.export(SAMPLE,tmp,
                 fetch=lambda u:archive(sample),
                 title="測試小說",convert=lambda s:s)
            self.assertTrue(result.name.endswith("-ixdzs665390.txt"))
            self.assertEqual(result.read_text(encoding="utf8"),sample.replace("\r\n","\n"))
            self.assertFalse(list(Path(tmp).glob("*.zip")))

    def test_simplified_txt_and_filename(self):
        from unittest.mock import patch
        sample="網文大神穿成網戀渣攻後，哨兵與嚮導在星際相遇。"
        def convert(text):
            for before,after in (("網","网"),("戀","恋"),("後","后"),
                                 ("與","与"),("嚮導","向导"),("際","际")):
                text=text.replace(before,after)
            return text
        with tempfile.TemporaryDirectory() as tmp:
            path=downloader.export(SAMPLE,tmp,fetch=lambda u:archive(sample),
                                   title="網戀渣攻後",convert=convert)
            self.assertIn("网恋渣攻后",path.name)
            self.assertEqual(path.read_text("utf-8"),convert(sample))

    def test_real_opencc_if_configured(self):
        import os
        if not os.environ.get("NOVELS_OPENCC_BIN"):
            self.skipTest("OpenCC is supplied via NixOS on production hosts")
        self.assertEqual(downloader.simplify("星際的哨兵與嚮導信息素"),
                         "星际的哨兵与向导信息素")

    def test_bad_download_and_empty_zip(self):
        for url in ("http://down7.ixdzs8.tw/b.zip",
                    "https://down7.ixdzs8.tw@evil.example/x",
                    "https://example.com/a.zip", "https://127.0.0.1/x"):
            with self.assertRaises(ValueError):
                downloader.allowed(url)
        self.assertEqual(downloader.allowed("https://down7.ixdzs8.tw/1_tw.zip"),
                         "https://down7.ixdzs8.tw/1_tw.zip")
        with self.assertRaises(ValueError):
            downloader.extract_txt(archive("junk",name="junk.exe"))

class OrientationTests(unittest.TestCase):
    def test_orientation_rules_and_bg_scope(self):
        examples=[
            ("現代言情", (), "romance", True),
            ("古代言情", (), "romance", True),
            ("耽美純愛", (), "bl", False),
            ("二次元同人", (), "fanfic", False),
            ("現代言情", ("百合",), "gl", False),
            ("古代言情", ("雙男主",), "bl", False),
            ("現代言情", ("無CP",), "ncp", False),
            ("二次元同人", ("GL",), "gl", False),
            ("玄幻奇幻", ("熱血",), "", False),
        ]
        for category,tags,want,accepted in examples:
            with self.subTest(category=category,tags=tags):
                orientation=ixdzs.orientation_of(category,tags)
                self.assertEqual(orientation,want)
                meta=ixdzs.Metadata("測試","作者",category,"簡介","2026-12-23",orientation)
                self.assertEqual(ixdzs.is_bg(meta),accepted)

    def test_html_tag_orientation(self):
        e=Entry("665390",SAMPLE,"","","","2026-12-23","new_book")
        html=detail().replace("耽美純愛","現代言情").replace(
            '<p id="intro">', '<div class="tags">標籤：<em><a href="/tags/x">百合</a></em></div><p id="intro">')
        meta=ixdzs.parse_detail(html,e)
        self.assertEqual(meta.orientation,"gl")
        self.assertFalse(ixdzs.is_bg(meta))
        self.assertEqual(ixdzs.parse_detail(detail(),e).orientation,"bl")

    def test_search_detail_cache(self):
        source=ixdzs.Searcher()
        info=ixdzs.Metadata("標題","作者","古代言情","文案","2026-12-23","romance")
        with patch.object(ixdzs.Ixdzs,"metadata",return_value=info) as fetch:
            self.assertEqual(source.detail(SAMPLE),info)
            self.assertEqual(source.detail(SAMPLE),info)
            fetch.assert_called_once()

    def test_search_filter_and_cached_metadata(self):
        source=ixdzs.Searcher()
        original=search_page(next_page=True)
        with patch.object(source.http,"get",return_value=original) as get, patch.object(source,"detail") as read:
            read.return_value=ixdzs.Metadata("書名","作者","現代言情","簡介","2026-12-23","romance")
            results,status=source.search("重生",1,"romance")
            self.assertEqual(len(results),1)
            self.assertEqual(results[0]["orientation"],"romance")
            self.assertEqual(results[0]["category"],"現代言情")
            self.assertEqual(status["next_page"],2)
            rows,state=source.search("重生",1,"bl")
            self.assertEqual(rows,[])
            self.assertEqual(state["next_page"],2)
            self.assertEqual(read.call_count,2)
            self.assertEqual(get.call_count,2)
        with patch.object(source.http,"get",return_value=original),patch.object(source,"detail",side_effect=OSError("failed")):
            rows,status=source.search("重生",1,"romance")
            self.assertEqual(rows,[])
            self.assertEqual(status["state"],"failed")
            self.assertIn("失败",status["message"])

    def test_bridge_filtered_search_and_detail(self):
        import sourcekit_bridge as bridge
        from unittest.mock import AsyncMock
        from sources import ixdzs as site
        result=([{"site":site.SITE, "book_url":SAMPLE,"title":"测试",
                  "category":"現代言情","orientation":"romance"}],
                {"state":"completed","count":1,"next_page":2})
        with patch.object(bridge, "BIN", "/fake"),patch.object(site.SEARCHER,"search",return_value=result) as search:
            rows=__import__("asyncio").run(bridge.search("测试",[site.SITE],category="romance"))
            self.assertEqual(len(rows["results"]),1)
            search.assert_called_once_with("测试",1,"romance")
            excluded=__import__("asyncio").run(bridge.search("测试",[site.SITE],category="male"))
            self.assertEqual(excluded["statuses"][site.SITE]["state"],"unsupported")
            self.assertEqual(search.call_count,1)


class CatalogScopeTests(unittest.TestCase):
    def test_bg_only_and_negative_cache(self):
        from catalog.sync import sync
        from catalog.store import connect,init
        from datetime import datetime
        from zoneinfo import ZoneInfo
        entries=[
            Entry(str(i),f"https://ixdzs.tw/read/{i}/","","","","2026-12-23","new_book")
            for i in (1,2,3)]
        src=ixdzs.Ixdzs()
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"catalog.sqlite3"
            stamp=datetime(2026,12,23,12,0,tzinfo=ZoneInfo("Asia/Singapore"))
            def metadata(e):
                cats={"1":"現代言情","2":"耽美純愛","3":"古代言情"}
                category=cats[e.external_id]
                return ixdzs.Metadata("測試"+e.external_id,"作者"+e.external_id,
                                      category,"簡介",e.uploaded,
                                      ixdzs.orientation_of(category))
            with patch.object(src,"page",return_value=(entries,False)),\
                 patch.object(src,"metadata",side_effect=metadata) as read,\
                 patch("catalog.sync.now",return_value=stamp):
                runs=sync(db,{src.source_id:src},max_pages=2)
                self.assertTrue(runs[0][2],runs)
                self.assertEqual(read.call_count,3)
                runs=sync(db,{src.source_id:src},max_pages=2)
                self.assertTrue(runs[0][2],runs)
                self.assertEqual(read.call_count,3)
            with connect(db) as conn:
                self.assertEqual([r["external_id"] for r in conn.execute(
                    "SELECT external_id FROM book_sources ORDER BY external_id")],["1","3"])
                self.assertEqual([r["external_id"] for r in conn.execute(
                    "SELECT external_id FROM source_rejections")],["2"])

    def test_prune_legacy_and_preserve_other_source(self):
        from catalog.store import connect,init,upsert,prune_out_of_scope
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"catalog.sqlite3"
            init(path)
            with connect(path) as db:
                bad=Entry("1","https://ixdzs.tw/read/1/","不合","作者一",
                          "耽美純愛","2026-12-23","new_book")
                shared=Entry("2","https://ixdzs.tw/read/2/","共享","作者二",
                             "耽美純愛","2026-12-23","new_book")
                good=Entry("3","https://ixdzs.tw/read/3/","言情","作者三",
                           "現代言情","2026-12-23","new_book")
                for e in (bad,shared,good):
                    upsert(db,"ixdzs",e,ixdzs.Metadata(e.title,e.author,e.category,"簡介","2026-12-23"),"2026-12-23")
                other=Entry("99","https://www.ijjxsxzw.com/txt/99.html","共享","作者二",
                            "耽美純愛","2026-12-23","latest_upload")
                upsert(db,"jiujiu",other,ixdzs.Metadata(other.title,other.author,other.category,
                                                        "簡介","2026-12-23"),"2026-12-23")
                self.assertEqual(db.execute("SELECT count(*) FROM books").fetchone()[0],3)
                prune_out_of_scope(db,"ixdzs",ixdzs.Ixdzs().include_category,"2026-12-23")
                self.assertEqual(db.execute("SELECT count(*) FROM books").fetchone()[0],2)
                self.assertEqual(db.execute("SELECT count(*) FROM memberships WHERE source='ixdzs'").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM book_sources WHERE source='jiujiu'").fetchone()[0],1)
                self.assertEqual(db.execute("SELECT count(*) FROM source_rejections").fetchone()[0],2)
