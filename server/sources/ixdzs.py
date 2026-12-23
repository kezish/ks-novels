"""ixdzs.tw: search, new-book sitemap, metadata, and ZIP download entry."""
from datetime import datetime
from threading import Lock
from urllib.parse import urlencode, urlsplit, parse_qs
import json
import re
import time
from xml.etree import ElementTree
from .base import Entry, Metadata, HTTP, parse, first, clean

BASE = "https://ixdzs.tw"
SITE = "sk_ixdzs"
SOURCE = "ixdzs"
SITEMAP = BASE + "/sitemap/newbooks.xml"
PAGE_SIZE = 40


def book_url(raw):
    u = urlsplit(raw)
    m = re.fullmatch(r"/read/([1-9][0-9]{0,11})/?", u.path)
    if (u.scheme != "https" or u.hostname != "ixdzs.tw" or u.port not in (None, 443)
            or u.username is not None or u.password is not None or u.query or not m):
        raise ValueError("无效爱下电子书书籍地址")
    return f"{BASE}/read/{m[1]}/"


def book_id(raw):
    return book_url(raw).split("/")[-2]


def parse_newbooks(xml_text):
    root = ElementTree.fromstring(xml_text)
    if root.tag != "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset":
        raise ValueError("爱下电子书新书目录格式异常")
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    results = []
    seen = set()
    for item in root.findall(ns + "url"):
        target = (item.findtext(ns + "loc") or "").strip()
        uploaded = (item.findtext(ns + "lastmod") or "").strip()
        try:
            canonical = book_url(target)
            datetime.strptime(uploaded, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("爱下电子书新书目录存在无效记录") from exc
        identity = book_id(canonical)
        if identity in seen:
            raise ValueError("爱下电子书新书目录包含重复书籍")
        seen.add(identity)
        results.append(Entry(identity, canonical, "", "", "", uploaded, "new_book"))
    if not results:
        raise ValueError("爱下电子书新书目录为空")
    return results


def _by_id(root, name):
    return next((n for n in root.walk() if n.attrs.get("id") == name), None)


def parse_detail(html, entry):
    root = parse(html)
    title = clean(first(root, "h1").text())
    author = clean(first(root, "a", "bauthor").text())
    category = clean(first(root, "a", "nsort").text())
    intro = _by_id(root, "intro")
    description = clean(intro.text()) if intro else ""
    if not title or not author or not description:
        raise ValueError("爱下电子书详情页缺少书名、作者或简介")
    published = entry.uploaded
    # datePublished is the book's original upload date; latest chapter changes are separate.
    for script in root.find("script"):
        if script.attrs.get("type") != "application/ld+json":
            continue
        try:
            data = json.loads("".join(c for c in script.children if isinstance(c, str)))
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict) and data.get("@type") == "Book":
            value = str(data.get("datePublished", ""))[:10]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                published = value
            break
    return Metadata(title, author, category or entry.category, description[:30000], published)


def parse_results(html, keyword, page):
    root = parse(html)
    rows = []
    seen = set()
    for card in root.find("li", "burl"):
        link = first(first(card, "h3", ), "a")
        try:
            target = book_url(link.attrs.get("href", "") if link.attrs.get("href", "").startswith("https://") else
                              BASE + link.attrs.get("href", ""))
        except ValueError:
            continue
        if target in seen:
            continue
        seen.add(target)
        title = clean(link.text())
        author = clean(first(card, "span", "bauthor").text())
        if title:
            rows.append(dict(site=SITE, title=title, author=author,
                             book_url=target, category="", published=""))
    if not rows and "搜索結果" not in root.text() and "搜索结果" not in root.text():
        raise ValueError("爱下电子书搜索页面结构异常")
    # The site's search pager uses one-based page indices.
    more = False
    for a in root.find("a"):
        href = a.attrs.get("href", "")
        if not href.startswith("/bsearch?"):
            continue
        query = parse_qs(urlsplit(href).query)
        if query.get("q") == [keyword] and query.get("page") == [str(page + 1)]:
            more = True
            break
    return rows, more


class Ixdzs:
    source_id = SOURCE
    display_name = "爱下电子书"
    download_kind = "queued"
    modes = ("new_book",)

    def __init__(self):
        self.http = HTTP({"ixdzs.tw"}, interval=2.5)
        self._entries = None

    def page(self, mode, page):
        if mode != "new_book" or page < 0:
            raise ValueError("无效爱下电子书采集模式")
        if self._entries is None:
            self._entries = parse_newbooks(self.http.get(SITEMAP))
        start = page * PAGE_SIZE
        return self._entries[start:start + PAGE_SIZE], start + PAGE_SIZE < len(self._entries)

    def metadata(self, entry):
        return parse_detail(self.http.get(book_url(entry.url)), entry)

    def download(self, url):
        return "queued", book_url(url)


class Searcher:
    def __init__(self):
        self.http = HTTP({"ixdzs.tw"}, interval=2.0)
        self.lock = Lock()

    def search(self, keyword, page=1):
        if not keyword.strip() or page < 1 or page > 500:
            return [], {"state": "failed", "count": 0, "message": "搜索参数无效"}
        with self.lock:
            url = BASE + "/bsearch?" + urlencode({"q": keyword, "page": page})
            try:
                rows, more = parse_results(self.http.get(url), keyword, page)
                return rows, {"state": "completed", "count": len(rows),
                              "pages": 1, "next_page": page + 1 if more else None}
            except Exception as exc:
                return [], {"state": "failed", "count": 0,
                            "message": "爱下电子书搜索暂不可用：" + str(exc)[:100]}


SEARCHER = Searcher()


def read_intro(url):
    entry = Entry(book_id(url), book_url(url), "", "", "", "", "new_book")
    meta = Ixdzs().metadata(entry)
    return {"title": meta.title, "author": meta.author,
            "description": meta.description, "kind": "site"}
