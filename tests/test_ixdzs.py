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
            value=downloader.extract_txt(archive(sample,codec))
            self.assertEqual(value.decode("utf8"),sample.replace("\r\n","\n"))
        with tempfile.TemporaryDirectory() as tmp:
            result=downloader.export(SAMPLE,tmp,
                 fetch=lambda u:archive(sample),
                 title="測試小說")
            self.assertTrue(result.name.endswith("-ixdzs665390.txt"))
            self.assertEqual(result.read_text(encoding="utf8"),sample.replace("\r\n","\n"))
            self.assertFalse(list(Path(tmp).glob("*.zip")))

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
