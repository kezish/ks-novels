"""Download ixdzs.tw's ZIP archive, extract TXT, and re-encode to UTF-8."""
import argparse
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .ixdzs import BASE, book_id, book_url, Ixdzs
from .base import Entry

MAX_ARCHIVE = 40 * 1024 * 1024
MAX_TEXT = 90 * 1024 * 1024


def allowed(url):
    u = urlsplit(url)
    host = u.hostname or ""
    if (u.scheme != "https" or u.port not in (None, 443) or u.username is not None
            or u.password is not None or not
            (host == "ixdzs.tw" or re.fullmatch(r"down[0-9]+\.ixdzs8\.(?:tw|com)", host))):
        raise ValueError("爱下电子书下载跳转地址异常")
    return url


def download_archive(url):
    identity = book_id(url)
    target = f"{BASE}/down?id={identity}&type=zip"
    class Redirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            allowed(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    opener = build_opener(Redirect())
    allowed(target)
    # The source endpoint currently rejects browser User-Agent headers (HTTP 403).
    req = Request(target)
    with opener.open(req, timeout=50) as response:
        allowed(response.url)
        data = response.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE:
        raise ValueError("爱下电子书压缩包超过40 MiB限制")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ValueError("爱下电子书下载内容不是ZIP压缩包")
    return data


def simplify(text):
    """Convert Taiwanese traditional Chinese to simplified UTF-8 via OpenCC."""
    executable = os.environ.get("NOVELS_OPENCC_BIN") or shutil.which("opencc")
    if not executable:
        raise RuntimeError("OpenCC 未配置：检查 NOVELS_OPENCC_BIN 的 NixOS 部署")
    proc=subprocess.run([executable,"-c","tw2sp.json"],
                        input=text.encode("utf-8"),capture_output=True,timeout=120)
    if proc.returncode:
        raise RuntimeError("OpenCC 转换失败：" + proc.stderr.decode("utf-8","replace")[:300])
    return proc.stdout.decode("utf-8")


def extract_txt(archive, convert=None):
    convert = convert or simplify
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        entries = [e for e in z.infolist() if not e.is_dir() and e.filename.lower().endswith(".txt")]
        if not entries or len(entries) > 2000:
            raise ValueError("爱下电子书压缩包缺少有效TXT文件")
        if sum(e.file_size for e in entries) > MAX_TEXT:
            raise ValueError("爱下电子书解压后内容超过90 MiB限制")
        pieces = []
        for entry in entries:
            raw = z.read(entry)
            if len(raw) != entry.file_size:
                raise ValueError("压缩包内TXT数据不完整")
            for codec in ("utf-8-sig", "gb18030", "big5", "cp950"):
                try:
                    content = raw.decode(codec)
                    break
                except UnicodeError:
                    continue
            else:
                raise ValueError("TXT编码无法识别")
            if "\x00" in content:
                raise ValueError("压缩包中TXT包含二进制数据")
            pieces.append(content.replace("\r\n", "\n").replace("\r", "\n"))
    return convert("\n\n".join(pieces)).encode("utf-8")


def export(url, directory, fetch=None, title=None, convert=None):
    url = book_url(url)
    identity = book_id(url)
    if title is None:
        source = Ixdzs()
        detail = source.metadata(Entry(identity, url, "", "", "", "", "new_book"))
        title = detail.title
    body = (fetch or download_archive)(url)
    convert = convert or simplify
    content = extract_txt(body,convert=convert)
    if not content:
        raise ValueError("爱下电子书TXT为空")
    target = Path(directory).resolve()
    target.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", convert(title)).strip(" .") or "爱下电子书"
    safe = safe.encode("utf-8")[:174].decode("utf-8", "ignore")
    path = target / f"{safe}-ixdzs{identity}.txt"
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target, prefix=".ixdzs-", suffix=".part", delete=False) as out:
            temp = Path(out.name)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    try:
        result = export(args.url, args.output_dir)
        print("completed: 1/1 completed, 0 failed", file=sys.stderr, flush=True)
        print(result, flush=True)
        return 0
    except Exception as exc:
        print("爱下电子书下载失败：" + str(exc), file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
