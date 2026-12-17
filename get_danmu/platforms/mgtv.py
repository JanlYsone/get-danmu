"""芒果TV：搜索 + 分集定位（手机端搜索接口需要 did + seqId 签名参数）"""

import hashlib
import time

from get_danmu.platforms.base import BasePlatform, Episode, Media, PlatformError, UA_PC

SEARCH_URL = (
    "https://mobileso.bz.mgtv.com/aphone/search/rebirth/v2"
    "?q=%s&_support=10100001&device=23127PN0CC&osVersion=16&appVersion=9.3.3"
    "&did=%s&mac=%s&seqId=%s&ticket=&userId=0&osType=android&type=10&abroad=0"
)
SHOWLIST_URL = (
    "https://pcweb.api.mgtv.com/variety/showlist"
    "?allowedRC=1&collection_id=%s&month=%s&page=1&_support=10000000"
)
UA_ANDROID = "Dalvik/2.1.0 (Linux; U; Android 16; 23127PN0CC Build/AP1A.240505.003)"


def _duration_seconds(value):
    if not value:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    try:
        seconds = 0
        for part in str(value).strip().split(":"):
            seconds = seconds * 60 + int(part)
        return seconds
    except ValueError:
        return 0


class MgtvPlatform(BasePlatform):
    name = "mgtv"
    display = "芒果TV"

    def __init__(self, proxy=None, cookie=None, timeout=15):
        super().__init__(proxy=proxy, cookie=cookie, timeout=timeout)
        self._device_id = hashlib.md5(
            ("get-danmu-mango-%d" % int(time.time() * 1000)).encode()
        ).hexdigest()

    def _sign_seq(self):
        stamp = int(time.time() * 1000)
        return hashlib.md5(("%s.%d" % (self._device_id, stamp)).encode()).hexdigest()

    def search(self, keyword):
        url = SEARCH_URL % (keyword, self._device_id, self._device_id, self._sign_seq())
        resp = self._get(url, headers={"User-Agent": UA_ANDROID, "Accept": "application/json"})
        try:
            data = resp.json()
        except ValueError:
            raise PlatformError("[芒果TV] 搜索返回非 JSON")
        if data.get("code") not in (200, "200", 0):
            raise PlatformError("[芒果TV] 搜索失败 code=%s" % data.get("code"))

        results = []
        for content in (data.get("data") or {}).get("contents") or []:
            if content.get("type") != "mediaRebirthV2":
                continue
            for item in content.get("data") or []:
                clip_id = item.get("clipId")
                title = (item.get("title") or "").replace("<em>", "").replace("</em>", "")
                if not clip_id or not title:
                    continue
                desc = item.get("desc")
                desc_text = desc[0] if isinstance(desc, list) and desc else (desc or "")
                year = None
                for token in str(desc_text).split("/"):
                    token = token.strip()
                    if token.isdigit() and len(token) == 4:
                        year = int(token)
                        break
                media_type = ""
                if "类型:" in str(desc_text):
                    media_type = str(desc_text).split("类型:")[1].split("/")[0].strip()
                results.append(Media(
                    platform=self.name,
                    media_id=str(clip_id),
                    title=title,
                    year=year,
                    media_type=media_type,
                    episode_count=int(item.get("videoCount") or 0),
                ))
        return results

    def episodes(self, media):
        results = []
        seen = set()
        months = [""]
        tried = set()

        while months:
            month = months.pop(0)
            if month in tried:
                continue
            tried.add(month)
            resp = self._get(
                SHOWLIST_URL % (media.media_id, month),
                headers={"User-Agent": UA_PC, "Referer": "https://www.mgtv.com/"},
            )
            try:
                data = resp.json()
            except ValueError:
                break
            payload = data.get("data") or {}

            for item in payload.get("list") or []:
                if item.get("src_clip_id") != media.media_id:
                    continue
                if item.get("isnew") == "2":
                    continue
                video_id = item.get("video_id")
                if not video_id or video_id in seen:
                    continue
                seen.add(video_id)
                title = ("%s %s" % (item.get("t2") or "", item.get("t1") or "")).strip()
                results.append(Episode(
                    index=None,
                    title=title or (item.get("t3") or ""),
                    url="https://www.mgtv.com/b/%s/%s.html" % (media.media_id, video_id),
                    extra={
                        "video_id": video_id,
                        "publish_date": item.get("t2") or "",
                        "duration": _duration_seconds(item.get("time")),
                    },
                ))

            if month == "":
                for tab in payload.get("tab_m") or []:
                    tab_month = tab.get("m")
                    if tab_month and tab_month not in tried:
                        months.append(tab_month)
        return results
