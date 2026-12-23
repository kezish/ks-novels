"""ixdzs.tw: search, new-book sitemap, metadata, and ZIP download entry."""
from datetime import datetime
from threading import Lock
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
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
BG_CATEGORIES = frozenset(("現代言情", "古代言情"))
CACHE_LIMIT = 1024


def orientation_of(category, tags=()):
    """Only claim an orientation when the source category or explicit tags support it."""
    markers = {re.sub(r"\s+", "", x).casefold() for x in tags}
    if markers.intersection({"無cp", "无cp", "無cp向", "无cp向", "無感情線", "无感情线"}):
        return "ncp"
    if markers.intersection({"gl", "百合", "純百合", "纯百合", "雙女主", "双女主", "女女"}):
        return "gl"
    if markers.intersection({"bl", "耽美", "雙男主", "双男主", "男男"}):
        return "bl"
    if category == "耽美純愛":
        return "bl"
    if category in BG_CATEGORIES:
        return "romance"
    if category == "二次元同人":
        return "fanfic"
    return ""


def tags_from(root):
    group = first(root, "div", "tags")
    return tuple(clean(a.text()) for em in group.find("em") for a in em.find("a") if clean(a.text()))


def is_bg(meta):
    return meta.category in BG_CATEGORIES and meta.orientation == "romance"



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
    category = category or entry.category
    return Metadata(title, author, category, description[:30000], published,
                    orientation_of(category, tags_from(root)))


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

    def include(self, metadata):
        return is_bg(metadata)

    def include_category(self, category):
        # Existing rows from an older release can be pruned using their stored category.
        return category in BG_CATEGORIES

    def download(self, url):
        return "queued", book_url(url)


class Searcher:
    def __init__(self):
        self.http = HTTP({"ixdzs.tw"}, interval=2.0)
        self.lock = Lock()
        self.details = OrderedDict()

    def detail(self, url):
        url = book_url(url)
        with self.lock:
            cached = self.details.get(url)
            if cached is not None:
                self.details.move_to_end(url)
                return cached
        source = Ixdzs()
        info = source.metadata(Entry(book_id(url), url, "", "", "", "", "new_book"))
        with self.lock:
            self.details[url] = info
            self.details.move_to_end(url)
            while len(self.details) > CACHE_LIMIT:
                self.details.popitem(last=False)
        return info

    def search(self, keyword, page=1, category=""):
        if not keyword.strip() or page < 1 or page > 500:
            return [], {"state": "failed", "count": 0, "message": "搜索参数无效"}
        url = BASE + "/bsearch?" + urlencode({"q": keyword, "page": page})
        try:
            # The list itself has no genre metadata.
            with self.lock:
                rows, more = parse_results(self.http.get(url), keyword, page)
        except Exception as exc:
            return [], {"state": "failed", "count": 0,
                        "message": "爱下电子书搜索暂不可用：" + str(exc)[:100]}
        errors = 0
        if category:
            # Fetch individual book pages only for category-filtered searches.
            # Three bounded workers prevent 20 serial HTTP round-trips.
            def enrich(row):
                try:
                    info = self.detail(row["book_url"])
                    row = {**row, "category": info.category,
                           "orientation": info.orientation, "published": info.uploaded}
                    return row, None
                except Exception as exc:
                    return None, exc
            with ThreadPoolExecutor(max_workers=3) as pool:
                responses = list(pool.map(enrich, rows))
            errors = sum(error is not None for _, error in responses)
            rows = [row for row, error in responses
                    if row is not None and
                    (row["orientation"] == category or
                     (category == "fanfic" and row["category"] == "二次元同人"))]
        else:
            with self.lock:
                cached = dict(self.details)
            rows = [{**row, "category": cached[row["book_url"]].category,
                     "orientation": cached[row["book_url"]].orientation,
                     "published": cached[row["book_url"]].uploaded}
                    if row["book_url"] in cached else row for row in rows]
        status = {"state": "failed" if errors and not rows else "completed",
                  "count": len(rows), "pages": 1,
                  "next_page": page + 1 if more else None}
        if errors:
            status["message"] = f"{errors} 本详情读取失败，已跳过无法确认分类的结果"
        return rows, status


SEARCHER = Searcher()


def read_intro(url):
    meta = SEARCHER.detail(url)
    return {"title": meta.title, "author": meta.author,
            "description": meta.description, "category": meta.category,
            "orientation": meta.orientation, "kind": "site"}
