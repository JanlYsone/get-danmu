"""腾讯视频：搜索 + 分集定位"""

import json

from get_danmu.platforms.base import BasePlatform, Episode, Media, PlatformError, UA_PC

SEARCH_URL = (
    "https://pbaccess.video.qq.com/trpc.videosearch.mobile_search.MultiTerminalSearch/MbSearch"
    "?vplatform=2"
)
EPISODE_URL = (
    "https://pbaccess.video.qq.com/trpc.universal_backend_service.page_server_rpc.PageServer/"
    "GetPageData?video_appid=3000010&vversion_name=8.2.96&vversion_platform=2"
)
ALLOWED_TYPES = {"电视剧", "动漫", "电影", "纪录片", "综艺", "综艺节目"}


class TencentPlatform(BasePlatform):
    name = "tencent"
    display = "腾讯视频"

    def _headers(self, referer):
        return {
            "Content-Type": "application/json",
            "Origin": "https://v.qq.com",
            "Referer": referer,
            "User-Agent": UA_PC,
            "Accept": "application/json, text/plain, */*",
        }

    def search(self, keyword):
        payload = {
            "version": "25071701",
            "clientType": 1,
            "filterValue": "",
            "uuid": "0379274D-05A0-4EB6-A89C-878C9A460426",
            "query": keyword,
            "retry": 0,
            "pagenum": 0,
            "isPrefetch": True,
            "pagesize": 30,
            "queryFrom": 0,
            "searchDatakey": "",
            "transInfo": "",
            "isneedQc": True,
            "preQid": "",
            "adClientInfo": "",
            "extraInfo": {
                "multi_terminal_pc": "1",
                "themeType": "1",
                "sugRelatedIds": "{}",
                "appVersion": "",
            },
        }
        data = self._post_json(
            SEARCH_URL, json.dumps(payload, ensure_ascii=False),
            self._headers("https://v.qq.com/x/search/?q=&stag=&smartbox_ab="),
        )
        if data.get("ret") != 0:
            raise PlatformError("[腾讯视频] 搜索失败 ret=%s" % data.get("ret"))

        items = []
        areas = (data.get("data") or {}).get("areaBoxList") or []
        for box in areas:
            if box.get("boxId") == "MainNeed" and box.get("itemList"):
                items = box["itemList"]
                break
        if not items:
            items = (((data.get("data") or {}).get("normalList") or {}).get("itemList") or [])

        results = []
        for item in items:
            info = item.get("videoInfo") or {}
            doc = item.get("doc") or {}
            media_id = doc.get("id")
            title = (info.get("title") or "").replace("<em>", "").replace("</em>", "")
            if not media_id or not title:
                continue
            media_type = info.get("typeName") or ""
            if media_type and media_type not in ALLOWED_TYPES:
                continue
            sites = (info.get("playSites") or []) + (info.get("episodeSites") or [])
            if sites and not any(site.get("enName") == "qq" for site in sites):
                continue
            episode_count = 0
            if media_type != "电影":
                episode_count = (info.get("subjectDoc") or {}).get("videoNum") or 0
            results.append(Media(
                platform=self.name,
                media_id=str(media_id),
                title=title,
                year=info.get("year") or None,
                media_type=media_type,
                episode_count=int(episode_count or 0),
                extra={"sub_title": info.get("subTitle")},
            ))
        return results

    def episodes(self, media):
        cid = media.media_id
        results = []
        seen = set()
        page_num = 0
        while page_num < 10:
            payload = {
                "has_cache": 1,
                "page_params": {
                    "req_from": "web_vsite",
                    "page_id": "vsite_episode_list",
                    "page_type": "detail_operation",
                    "id_type": "1",
                    "page_size": "",
                    "cid": cid,
                    "vid": "",
                    "lid": "",
                    "page_num": str(page_num) if page_num else "",
                    "page_context": "cid=%s&detail_page_type=1&req_from=web_vsite&"
                                    "req_from_second_type=&req_type=0" % cid,
                    "detail_page_type": "1",
                },
            }
            data = self._post_json(
                EPISODE_URL, json.dumps(payload, ensure_ascii=False),
                self._headers("https://v.qq.com/x/cover/%s.html" % cid),
            )
            if data.get("ret") != 0:
                break

            has_next = False
            added = 0
            for module_list in ((data.get("data") or {}).get("module_list_datas") or []):
                for module in module_list.get("module_datas") or []:
                    params = module.get("module_params") or {}
                    if params.get("has_next") in (True, "true"):
                        has_next = True
                    item_lists = (module.get("item_data_lists") or {}).get("item_datas") or []
                    for item in item_lists:
                        params_item = item.get("item_params") or {}
                        vid = params_item.get("vid")
                        if not vid or vid in seen:
                            continue
                        if params_item.get("is_trailer") == "1":
                            continue
                        seen.add(vid)
                        added += 1
                        title = params_item.get("union_title") or params_item.get("title") or ""
                        index = params_item.get("episode_on_chapter")
                        try:
                            index = int(index) if index not in (None, "") else None
                        except (TypeError, ValueError):
                            index = None
                        results.append(Episode(
                            index=index,
                            title=title,
                            url="https://v.qq.com/x/cover/%s/%s.html" % (cid, vid),
                            extra={"vid": vid, "publish_date": params_item.get("publish_date"),
                                   "duration": params_item.get("duration")},
                        ))
            if not has_next or added == 0:
                break
            page_num += 1
        return results
