import math
import re
import time

import requests

from get_danmu.platforms.base import UA_PC

VINFO_URL = "https://pcweb.api.mgtv.com/player/vinfo?video_id=%s&cid=%s"
OPBARRAGE_URL = "https://galaxy.bz.mgtv.com/cdn/opbarrage"


class MgtvFetcher:
    """芒果TV弹幕抓取器（网页播放器 opbarrage 接口，按分钟分页，time 单位为毫秒）"""

    def __init__(self, url: str, proxy: str):
        self.url = url
        self.proxy = proxy
        self.proxies = {
            "http": self.proxy,
            "https": self.proxy,
        } if proxy else None

    def run(self, start_second: int = None, end_second: int = None, progress_callback: object = None):
        """执行抓取任务"""
        match = re.search(r"b/([^/]+)/([^/.]+)\.html", self.url)
        if not match:
            raise ValueError("无法从链接解析芒果TV cid/vid: %s" % self.url)
        cid, vid = match.group(1), match.group(2)
        headers = {"User-Agent": UA_PC, "Referer": self.url}
        session = requests.Session()

        resp = session.get(VINFO_URL % (vid, cid), headers=headers, proxies=self.proxies, timeout=15)
        info = (resp.json().get("data") or {})
        title = ("%s %s" % (info.get("clip_name") or "", info.get("t2") or "")).strip()
        duration = int(info.get("duration") or 0)

        start_ms = max(0, int(start_second or 0)) * 1000
        end_ms = int(end_second) * 1000 if end_second else duration * 1000
        if duration:
            end_ms = min(end_ms, duration * 1000)

        total_steps = max(1, int(math.ceil(end_ms / 60000.0)))
        data_upload = []
        seen = set()
        time_ms = start_ms

        while time_ms < end_ms:
            resp = session.get(
                OPBARRAGE_URL,
                params={
                    "vid": vid,
                    "cid": cid,
                    "ticket": "",
                    "time": time_ms,
                    "allowedRC": "1",
                },
                headers=headers,
                proxies=self.proxies,
                timeout=15,
            )
            payload = resp.json()
            data = payload.get("data") or {}
            items = data.get("items") or []
            next_ms = data.get("next")
            interval = data.get("interval") or 60

            for item in items:
                content = str(item.get("content") or "").strip()
                if not content:
                    continue
                item_key = item.get("ids") or item.get("id")
                if item_key is not None:
                    if item_key in seen:
                        continue
                    seen.add(item_key)
                item_time = int(item.get("time") or 0)
                if item_time < start_ms or item_time >= end_ms:
                    continue

                position = item.get("v2_position")
                if position == 1:
                    mode = 5
                elif position == 2:
                    mode = 4
                elif item.get("type") == 3:
                    mode = 5
                else:
                    mode = 1

                color = 16777215
                left = (item.get("v2_color") or {}).get("color_left") or {}
                try:
                    if left:
                        color = (
                            int(left.get("r", 255)) * 256 * 256
                            + int(left.get("g", 255)) * 256
                            + int(left.get("b", 255))
                        )
                except (TypeError, ValueError):
                    color = 16777215

                data_upload.append({
                    "time_offset": item_time,
                    "mode": mode,
                    "font_size": 25,
                    "color": color,
                    "timestamp": int(time.time()),
                    "content": content,
                })

            if progress_callback:
                done = min(max(1, int(math.ceil(time_ms / 60000.0)) + 1), total_steps)
                progress_callback(done, total_steps)
            if not next_ms or next_ms <= time_ms:
                next_ms = time_ms + int(interval) * 1000
            time_ms = int(next_ms)

        return data_upload, duration, title
