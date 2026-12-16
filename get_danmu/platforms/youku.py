"""优酷：搜索 + 分集定位（分集走 openapi，无需签名；抓取仍需 Cookie）"""

import time

from get_danmu.platforms.base import BasePlatform, Episode, Media, PlatformError, UA_PC

SEARCH_URL = "https://search.youku.com/api/search?keyword=%s&page=1"
SHOW_VIDEOS_URL = (
    "https://openapi.youku.com/v2/shows/videos.json"
    "?client_id=53e6cc67237fc59a&package=com.huawei.hwvplayer.youku"
    "&ext=show&show_id=%s&page=%d&count=%d"
)


class YoukuPlatform(BasePlatform):
    name = "youku"
    display = "优酷"

    def search(self, keyword):
        resp = self._get(SEARCH_URL % keyword, headers={
            "User-Agent": UA_PC,
            "Referer": "https://so.youku.com/",
            "Cookie": self.cookie,
        })
        try:
            data = resp.json()
        except ValueError:
            raise PlatformError("[优酷] 搜索返回非 JSON")

        results = []
        seen = set()

        def walk(node):
            if isinstance(node, dict):
                payload = node.get("data")
                if isinstance(payload, dict):
                    show_id = payload.get("showId") or payload.get("realShowId")
                    track = (((payload.get("action") or {}).get("report") or {}).get("trackInfo") or {})
                    title = (track.get("object_title") or "").strip()
                    if show_id and title and show_id not in seen:
                        seen.add(show_id)
                        feature = payload.get("feature") or ""
                        year = None
                        for token in feature.split("·"):
                            if token.strip().isdigit() and len(token.strip()) == 4:
                                year = int(token.strip())
                        results.append(Media(
                            platform=self.name,
                            media_id=show_id,
                            title=title,
                            year=year,
                            media_type=(feature.split("·")[1].strip() if "·" in feature else ""),
                            episode_count=int(payload.get("episodeTotal") or 0),
                            extra={
                                "has_youku": bool(payload.get("hasYouku")),
                                "doc_id": payload.get("docId"),
                            },
                        ))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(data.get("originNodes"))
        return results

    # ---------------- 分集 ----------------
    def _openapi_episodes(self, show_id):
        """openapi 分页拉全部分集，字段含 seq/stage/link/duration"""
        results = []
        seen = set()
        page = 1
        page_size = 50
        total = None
        while page <= 40:
            resp = self._get(
                SHOW_VIDEOS_URL % (show_id, page, page_size),
                headers={"User-Agent": UA_PC},
            )
            try:
                data = resp.json()
            except ValueError:
                break
            videos = data.get("videos") or []
            if total is None:
                total = data.get("total")
            if not videos:
                break
            for item in videos:
                vid = item.get("id")
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                index = item.get("seq")
                try:
                    index = int(index) if index not in (None, "") else None
                except (TypeError, ValueError):
                    index = None
                link = item.get("link") or ("https://v.youku.com/v_show/id_%s.html" % vid)
                results.append(Episode(
                    index=index,
                    title=item.get("title") or "",
                    url=link,
                    extra={
                        "vid": vid,
                        "stage": item.get("stage"),
                        "publish_date": item.get("published"),
                        "duration": item.get("duration"),
                    },
                ))
            if total is not None and page * page_size >= int(total):
                break
            page += 1
        return results

    def _search_episodes(self, media, parsed_label):
        """退路：直接按“剧名 + 期数/日期”搜单集视频"""
        episodes = []
        for keyword in [parsed_label, media.title]:
            if not keyword:
                continue
            try:
                resp = self._get(SEARCH_URL % keyword, headers={
                    "User-Agent": UA_PC, "Referer": "https://so.youku.com/", "Cookie": self.cookie,
                })
                data = resp.json()
            except Exception:
                continue
            found = []

            def walk(node):
                if isinstance(node, dict):
                    payload = node.get("data")
                    if isinstance(payload, dict):
                        video_id = payload.get("videoId")
                        title = (payload.get("title") or "").strip()
                        if video_id and title:
                            found.append((video_id, title))
                    for value in node.values():
                        walk(value)
                elif isinstance(node, list):
                    for value in node:
                        walk(value)

            walk(data.get("originNodes"))
            for video_id, title in found:
                episodes.append(Episode(
                    index=None, title=title,
                    url="https://v.youku.com/v_show/id_%s.html" % video_id,
                    extra={"video_id": video_id},
                ))
            if episodes:
                break
        return episodes

    def episodes(self, media, parsed_label=""):
        try:
            episodes = self._openapi_episodes(media.media_id)
            if episodes:
                return episodes
        except Exception:
            pass
        return self._search_episodes(media, parsed_label)
