"""Bark adapter for the existing notification outbox (runtime credential only)."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

class BarkRecommendations:
    def __init__(self, endpoint, device_key, timeout=8):
        u=urlsplit(endpoint)
        if (u.scheme != "http" or u.hostname != "127.0.0.1" or u.port is None or
                u.username or u.password or u.query or u.fragment or u.path not in ("","/")):
            raise ValueError("Bark endpoint must be a loopback HTTP address")
        if not device_key or len(device_key)>256:
            raise ValueError("Bark device credential is missing or invalid")
        self.endpoint=f"http://127.0.0.1:{u.port}/push"
        self.device_key=device_key
        self.timeout=timeout

    @classmethod
    def from_environment(cls):
        endpoint=os.environ.get("NOVELS_BARK_URL","")
        if not endpoint:
            return None
        credential_dir=os.environ.get("CREDENTIALS_DIRECTORY","")
        if not credential_dir:
            raise RuntimeError("Bark 通知启用，但缺少 systemd runtime credential")
        key=(Path(credential_dir)/"bark-device").read_text(encoding="utf-8").strip()
        return cls(endpoint,key)

    def send_recommendation(self, *, title, author, topics, day, url):
        payload={
            "device_key":self.device_key,
            "title":"面向ks推荐 · "+title[:75],
            "body":"作者："+(author or "未知")+" · 题材："+"/".join(topics),
            "url":url,
            "group":"ks-novels",
        }
        req=Request(self.endpoint,data=json.dumps(payload,ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type":"application/json; charset=utf-8"},method="POST")
        with urlopen(req,timeout=self.timeout) as r:
            if r.status!=200:
                raise RuntimeError("Bark 返回非成功状态")
            response=json.loads(r.read(8192).decode("utf-8"))
        if response.get("code")!=200:
            raise RuntimeError("Bark 拒绝推送")
