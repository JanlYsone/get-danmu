"""各平台搜索/分集解析的公共定义"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import requests

UA_PC = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


class PlatformError(Exception):
    """平台接口异常"""


@dataclass
class Media:
    """一部剧/一档综艺"""
    platform: str
    media_id: str
    title: str
    year: Optional[int] = None
    media_type: str = ""
    episode_count: int = 0
    aliases: List[str] = field(default_factory=list)
    extra: Dict = field(default_factory=dict)


@dataclass
class Episode:
    """单集/单期"""
    index: Optional[int]
    title: str
    url: str
    extra: Dict = field(default_factory=dict)


class BasePlatform:
    name = ""
    display = ""

    def __init__(self, proxy=None, cookie=None, timeout=15):
        self.timeout = timeout
        self.cookie = cookie or ""
        self.session = requests.Session()
        self.proxies = {"http": proxy, "https": proxy} if proxy else None

    # ---- 供子类使用的请求封装 ----
    def _get(self, url, headers=None, **kwargs):
        try:
            resp = self.session.get(
                url, headers=headers or {"User-Agent": UA_PC},
                timeout=self.timeout, proxies=self.proxies, **kwargs
            )
        except requests.RequestException as exc:
            raise PlatformError("[%s] 请求失败: %s" % (self.display, exc))
        return resp

    def _post_json(self, url, payload, headers=None):
        merged = {"User-Agent": UA_PC, "Content-Type": "application/json"}
        if headers:
            merged.update(headers)
        try:
            resp = self.session.post(
                url, data=payload, headers=merged,
                timeout=self.timeout, proxies=self.proxies
            )
        except requests.RequestException as exc:
            raise PlatformError("[%s] 请求失败: %s" % (self.display, exc))
        try:
            return resp.json()
        except ValueError:
            raise PlatformError("[%s] 返回非 JSON: %s" % (self.display, resp.text[:160]))

    # ---- 子类实现 ----
    def search(self, keyword):
        raise NotImplementedError

    def episodes(self, media):
        raise NotImplementedError
