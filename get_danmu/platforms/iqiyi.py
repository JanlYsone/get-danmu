"""爱奇艺：搜索 + 分集定位"""

from get_danmu.platforms.base import BasePlatform, Episode, Media, PlatformError, UA_PC

SEARCH_URL = "https://search.video.iqiyi.com/o?if=html5&key=%s&pageNum=1&pageSize=%d"
SEARCH_URL_PLAIN = "https://search.video.iqiyi.com/o?if=html5&key=%s"


class IqiyiPlatform(BasePlatform):
    name = "iqiyi"
    display = "爱奇艺"

    def search(self, keyword, page_size=10):
        # pageSize 超过 10 会被爱奇艺直接 403，这里先用 10，失败再退回不带分页的地址
        candidates = [SEARCH_URL % (keyword, page_size), SEARCH_URL_PLAIN % keyword]
        data = None
        last_error = ""
        for url in candidates:
            resp = self._get(url, headers={"User-Agent": UA_PC})
            try:
                data = resp.json()
                break
            except ValueError:
                last_error = "HTTP %d" % resp.status_code
                data = None
        if data is None:
            raise PlatformError("[爱奇艺] 搜索返回非 JSON（%s）" % last_error)

        docinfos = (data.get("data") or {}).get("docinfos") or []
        results = []
        for doc in docinfos:
            album = doc.get("albumDocInfo") or {}
            album_id = album.get("albumId")
            title = album.get("albumTitle")
            if not album_id or not title:
                continue
            release = str(album.get("releaseDate") or "")
            year = int(release[:4]) if release[:4].isdigit() else None
            aliases = []
            if album.get("albumAlias"):
                aliases = [x.strip() for x in str(album["albumAlias"]).split(";") if x.strip()]
            results.append(Media(
                platform=self.name,
                media_id=str(album_id),
                title=title,
                year=year,
                media_type=(album.get("channel") or "").split(",")[0],
                episode_count=int(album.get("itemTotalNumber") or 0),
                aliases=aliases,
                extra={
                    "album_link": album.get("albumLink"),
                    "videoinfos": album.get("videoinfos") or [],
                },
            ))
        return results

    def episodes(self, media):
        results = []
        for item in media.extra.get("videoinfos") or []:
            link = item.get("itemLink")
            if not link:
                continue
            index = item.get("itemNumber")
            try:
                index = int(index) if index is not None else None
            except (TypeError, ValueError):
                index = None
            results.append(Episode(
                index=index,
                title=item.get("itemTitle") or item.get("subTitle") or "",
                url=link,
                extra={"tv_id": item.get("tvId"), "issue_time": item.get("initialIssueTime")},
            ))
        return results
