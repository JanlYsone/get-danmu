"""夸克网盘 HTTP 客户端（基于网页版接口，需 Cookie）"""
import base64
import hashlib
import json
import time
from datetime import datetime, timezone
from email.utils import format_datetime

import requests


class QuarkError(Exception):
    """夸克接口返回错误"""


class QuarkClient:
    """夸克网盘客户端：目录遍历、路径解析、小文件上传、删除"""

    API = "https://drive.quark.cn/1/clouddrive"
    REFERER = "https://pan.quark.cn"
    UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) quark-cloud-drive/2.5.20 Chrome/100.0.4896.160 "
        "Electron/18.3.5.4-b478491100 Safari/537.36 Channel/pckk_other_ch"
    )
    OSS_AGENT = "aliyun-sdk-js/6.6.1 Chrome 98.0.4758.80 on Windows 10 64-bit"

    def __init__(self, cookie, proxy=None, timeout=30, base_dir="watching", watching_fid=None):
        if not cookie or not cookie.strip():
            raise QuarkError("夸克 Cookie 为空，请从浏览器复制完整 Cookie")
        self.cookie = cookie.strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        self._path_cache = {}
        # 网盘操作范围限制：只允许 base_dir（默认 /watching）及其子目录
        self.base_dir = "/" + (base_dir or "watching").strip("/")
        # 若已知 watching 的 fid，可完全跳过读取根目录列表
        self.watching_fid = watching_fid
        # watching 子树 fid 集合：扫描时登记，写操作仅允许集合内的 fid
        self._scope_fids = set()

    def _assert_scope(self, fid):
        if fid and fid not in self._scope_fids:
            raise QuarkError("安全限制：目标不在 %s 范围内，已拒绝写操作 fid=%s" % (self.base_dir, fid))

    # ---------------- 基础请求 ----------------
    def _merge_cookies(self, resp):
        """夸克会在响应里刷新 __puus/__pus，需要写回，否则长跑会掉登录态"""
        updated = False
        for name in ("__puus", "__pus"):
            if name not in resp.cookies:
                continue
            value = resp.cookies.get(name)
            parts = [p.strip() for p in self.cookie.split(";") if p.strip()]
            parts = [p for p in parts if not p.startswith(name + "=")]
            parts.append(f"{name}={value}")
            self.cookie = "; ".join(parts)
            updated = True
        return updated

    def _request(self, method, path, params=None, body=None):
        url = self.API + path
        query = {"pr": "ucpro", "fr": "pc"}
        if params:
            query.update(params)
        headers = {
            "Cookie": self.cookie,
            "Accept": "application/json, text/plain, */*",
            "Referer": self.REFERER,
            "User-Agent": self.UA,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            resp = self.session.request(
                method, url, params=query, headers=headers,
                data=json.dumps(body, ensure_ascii=False) if body is not None else None,
                timeout=self.timeout, proxies=self.proxies,
            )
        except requests.RequestException as exc:
            raise QuarkError(f"夸克请求失败: {exc}") from exc

        self._merge_cookies(resp)
        try:
            data = resp.json()
        except ValueError:
            raise QuarkError(f"夸克返回非 JSON（HTTP {resp.status_code}）: {resp.text[:200]}")

        if data.get("status", 200) >= 400 or data.get("code", 0) != 0:
            raise QuarkError(
                f"夸克接口错误 code={data.get('code')} status={data.get('status')} "
                f"message={data.get('message')}"
            )
        return data

    # ---------------- 目录 ----------------
    def list_dir(self, pdir_fid="0", page=1, size=100, sort="file_type:asc,updated_at:desc"):
        """列出目录内容，返回 (文件列表, 总数)"""
        data = self._request("GET", "/file/sort", params={
            "pdir_fid": pdir_fid,
            "_page": page,
            "_size": size,
            "_fetch_total": 1,
            "_fetch_sub_dirs": 1,
            "_sort": sort,
        })
        payload = data.get("data") or {}
        total = (data.get("metadata") or {}).get("_total", 0)
        return payload.get("list") or [], total

    def register_children(self, pdir_fid, items):
        """把已在范围内的目录条目登记进 scope，供后续写操作校验"""
        if pdir_fid not in self._scope_fids:
            return
        for item in items:
            fid = item.get("fid")
            if fid:
                self._scope_fids.add(fid)

    def iter_dir(self, pdir_fid="0", page_size=100):
        """分页遍历目录全部内容；watching 子树内的条目会登记进 scope 集合"""
        page = 1
        while True:
            items, total = self.list_dir(pdir_fid, page=page, size=page_size)
            self.register_children(pdir_fid, items)
            for item in items:
                yield item
            if page * page_size >= total or not items:
                return
            page += 1

    def _find_child_dir(self, pdir_fid, name):
        for item in self.iter_dir(pdir_fid):
            if item.get("dir") and item.get("file_name") == name:
                return item["fid"]
        return None

    def resolve_path(self, path):
        """把路径解析成 fid；仅允许 base_dir（/watching）及其子目录，其余一律拒绝"""
        norm = "/" + "/".join([p for p in (path or "").replace("\\", "/").split("/") if p.strip()])
        base = self.base_dir
        if ".." in norm.split("/"):
            raise QuarkError("安全限制：路径不允许包含 .. : %s" % norm)
        if norm != base and not norm.startswith(base + "/"):
            raise QuarkError("安全限制：仅允许操作 %s 及其子目录，已拒绝: %s" % (base, norm))
        if norm in self._path_cache:
            return self._path_cache[norm]

        # 定位 watching 的 fid：优先用配置的 fid（完全不读根目录），否则只读根目录一层找 watching
        if base in self._path_cache:
            base_fid = self._path_cache[base]
        elif self.watching_fid:
            base_fid = self.watching_fid
        else:
            base_fid = self._find_child_dir("0", base.strip("/"))
            if not base_fid:
                raise QuarkError("夸克根目录下未找到 %s，请先创建该文件夹" % base)
        self._path_cache[base] = base_fid
        self._scope_fids.add(base_fid)

        if norm == base:
            return base_fid

        fid = base_fid
        walked = base
        for segment in norm[len(base):].strip("/").split("/"):
            walked += "/" + segment
            if walked in self._path_cache:
                fid = self._path_cache[walked]
                continue
            found = self._find_child_dir(fid, segment)
            if not found:
                raise QuarkError("夸克目录不存在: %s" % walked)
            fid = found
            self._path_cache[walked] = fid
        return fid

    def mkdir(self, name, pdir_fid="0"):
        self._assert_scope(pdir_fid)
        data = self._request("POST", "/file", body={"dir_path": name, "pdir_fid": pdir_fid})
        fid = (data.get("data") or {}).get("fid")
        if fid:
            self._scope_fids.add(fid)
        return fid

    def find_file(self, pdir_fid, file_name):
        for item in self.iter_dir(pdir_fid, page_size=200):
            if not item.get("dir") and item.get("file_name") == file_name:
                return item
        return None

    def delete(self, fids):
        if not fids:
            return
        if isinstance(fids, str):
            fids = [fids]
        for fid in fids:
            self._assert_scope(fid)
        self._request("POST", "/file/delete", body={
            "action_type": 2, "filelist": list(fids), "exclude_fids": [],
        })

    # ---------------- 上传（单分片） ----------------
    def upload_bytes(self, file_name, data, pdir_fid="0", replace=True):
        """上传字节内容到指定目录；replace=True 时先删除同名文件"""
        self._assert_scope(pdir_fid)
        if isinstance(data, str):
            data = data.encode("utf-8")
        if replace:
            exist = self.find_file(pdir_fid, file_name)
            if exist:
                self.delete(exist["fid"])

        now_ms = int(time.time() * 1000)
        pre = self._request("POST", "/file/upload/pre", body={
            "ccp_hash_update": True,
            "dir_name": "",
            "file_name": file_name,
            "format_type": "application/octet-stream",
            "l_created_at": now_ms,
            "l_updated_at": now_ms,
            "pdir_fid": pdir_fid,
            "size": len(data),
        })
        pre_data = pre.get("data") or {}
        if pre_data.get("finish"):  # 秒传
            return pre_data.get("fid")

        task_id = pre_data["task_id"]

        # 上报文件 hash，否则 PDS 回调时 content_hash 取不到值会 400
        md5_hex = hashlib.md5(data).hexdigest()
        sha1_hex = hashlib.sha1(data).hexdigest()
        hash_resp = self._request("POST", "/file/update/hash", body={
            "md5": md5_hex, "sha1": sha1_hex, "task_id": task_id,
        })
        if (hash_resp.get("data") or {}).get("finish"):  # 秒传
            return (hash_resp.get("data") or {}).get("fid") or pre_data.get("fid")

        bucket = pre_data["bucket"]
        obj_key = pre_data["obj_key"]
        upload_id = pre_data["upload_id"]
        upload_url = pre_data["upload_url"]
        auth_info = pre_data["auth_info"]
        callback = pre_data.get("callback") or {}
        part_size = int((pre.get("metadata") or {}).get("part_size") or 4 * 1024 * 1024)
        total = len(data)
        parts = max(1, -(-total // part_size))
        content_type = "application/octet-stream"

        def oss_url():
            return f"https://{bucket}.{upload_url[7:]}/{obj_key}"

        def oss_time():
            return format_datetime(datetime.now(timezone.utc), usegmt=True)

        # 1) 分片上传
        etags = []
        for index in range(parts):
            offset = index * part_size
            chunk = data[offset:offset + part_size]
            part_number = index + 1
            date_str = oss_time()
            auth_meta = (
                f"PUT\n\n{content_type}\n{date_str}\n"
                f"x-oss-date:{date_str}\n"
                f"x-oss-user-agent:{self.OSS_AGENT}\n"
                f"/{bucket}/{obj_key}?partNumber={part_number}&uploadId={upload_id}"
            )
            auth_key = self._upload_auth(auth_info, auth_meta, task_id)
            resp = self.session.put(
                oss_url(),
                params={"partNumber": part_number, "uploadId": upload_id},
                data=chunk,
                headers={
                    "Authorization": auth_key,
                    "Content-Type": content_type,
                    "Referer": self.REFERER,
                    "x-oss-date": date_str,
                    "x-oss-user-agent": self.OSS_AGENT,
                },
                timeout=self.timeout * 3,
                proxies=self.proxies,
            )
            if resp.status_code != 200:
                raise QuarkError(f"分片上传失败 HTTP {resp.status_code}: {resp.text[:200]}")
            etags.append(resp.headers.get("Etag") or resp.headers.get("ETag"))

        # 2) 提交分片
        xml_body = '<?xml version="1.0" encoding="UTF-8"?>\n<CompleteMultipartUpload>\n'
        for index, etag in enumerate(etags, start=1):
            xml_body += f"<Part>\n<PartNumber>{index}</PartNumber>\n<ETag>{etag}</ETag>\n</Part>\n"
        xml_body += "</CompleteMultipartUpload>"
        content_md5 = base64.b64encode(hashlib.md5(xml_body.encode("utf-8")).digest()).decode()
        callback_b64 = base64.b64encode(
            json.dumps(callback, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode()
        date_str = oss_time()
        commit_meta = (
            f"POST\n{content_md5}\napplication/xml\n{date_str}\n"
            f"x-oss-callback:{callback_b64}\n"
            f"x-oss-date:{date_str}\n"
            f"x-oss-user-agent:{self.OSS_AGENT}\n"
            f"/{bucket}/{obj_key}?uploadId={upload_id}"
        )
        commit_auth = self._upload_auth(auth_info, commit_meta, task_id)
        resp = self.session.post(
            oss_url(),
            params={"uploadId": upload_id},
            data=xml_body.encode("utf-8"),
            headers={
                "Authorization": commit_auth,
                "Content-MD5": content_md5,
                "Content-Type": "application/xml",
                "Referer": self.REFERER,
                "x-oss-callback": callback_b64,
                "x-oss-date": date_str,
                "x-oss-user-agent": self.OSS_AGENT,
            },
            timeout=self.timeout * 3,
            proxies=self.proxies,
        )
        if resp.status_code != 200:
            raise QuarkError(f"提交分片失败 HTTP {resp.status_code}: {resp.text[:200]}")

        # 3) 完成上传
        self._request("POST", "/file/upload/finish", body={"obj_key": obj_key, "task_id": task_id})
        # 夸克列表有可见性延迟，直接返回 pre 分配的 fid，不靠 find_file 回读
        return pre_data.get("fid")

    def _upload_auth(self, auth_info, auth_meta, task_id):
        data = self._request("POST", "/file/upload/auth", body={
            "auth_info": auth_info,
            "auth_meta": auth_meta,
            "task_id": task_id,
        })
        auth_key = (data.get("data") or {}).get("auth_key")
        if not auth_key:
            raise QuarkError("获取上传签名失败（auth_key 为空）")
        return auth_key
