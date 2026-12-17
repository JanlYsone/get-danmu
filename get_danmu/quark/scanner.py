"""夸克网盘增量扫描：基于 SQLite 缓存做增量识别与删除感知"""
import time
from dataclasses import dataclass, field

VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov", ".wmv", ".flv",
    ".rmvb", ".webm", ".mpg", ".mpeg", ".iso",
}
IGNORE_SUFFIXES = (".td", ".downloading", ".!qb", ".part", ".tmp", ".qdl", ".hls")


def is_video_file(name):
    lower = (name or "").lower()
    if lower.endswith(IGNORE_SUFFIXES):
        return False
    dot = lower.rfind(".")
    return dot != -1 and lower[dot:] in VIDEO_EXTS


@dataclass
class ScanResult:
    new_files: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    dirs_scanned: int = 0
    full_scan: bool = False


class QuarkScanner:
    """扫描指定目录，把新增/变化的视频文件挑出来"""

    def __init__(self, client, store, root_path="/watching", min_age_seconds=120,
                 page_size=100, max_depth=3):
        self.client = client
        self.store = store
        root_path = root_path or "/watching"
        norm = "/" + "/".join(p for p in root_path.replace("\\", "/").split("/") if p.strip())
        base = getattr(client, "base_dir", "/watching")
        if norm != base and not norm.startswith(base + "/"):
            raise ValueError("扫描目录必须位于 %s 内，收到: %s" % (base, root_path))
        self.root_path = norm
        self.min_age_seconds = min_age_seconds
        self.page_size = page_size
        self.max_depth = max_depth

    def scan_once(self):
        root_fid = self.client.resolve_path(self.root_path)
        result = ScanResult()
        self._scan_dir(root_fid, self.root_path, result, depth=0)

        # 夸克 updated_at 是毫秒，cutoff 统一用毫秒比较
        cutoff_ms = (int(time.time()) - self.min_age_seconds) * 1000
        result.new_files = [row for row in self.store.pending(limit=500) if (row["updated_at"] or 0) <= cutoff_ms]
        return result

    def _scan_dir(self, fid, path, result, depth):
        if depth > self.max_depth:
            return
        result.dirs_scanned += 1

        cached = self.store.dir_state(path)
        first_page, total = self.client.list_dir(
            fid, page=1, size=self.page_size, sort="updated_at:desc"
        )
        max_updated = max([int(item.get("updated_at") or 0) for item in first_page], default=0)

        quick_stop = (
            cached is not None
            and cached.get("total") == total
            and cached.get("max_updated_at") == max_updated
            and first_page
            and all(self.store.get(item["fid"]) for item in first_page)
        )

        if quick_stop:
            items = first_page
        else:
            result.full_scan = True
            items = list(first_page)
            page = 1
            while page * self.page_size < total:
                page += 1
                more, _ = self.client.list_dir(fid, page=page, size=self.page_size, sort="updated_at:desc")
                if not more:
                    break
                items.extend(more)

        self.client.register_children(fid, items)

        alive = set()
        sub_dirs = []
        for item in items:
            item_fid = item.get("fid")
            name = item.get("file_name") or ""
            if item.get("dir"):
                if not name.startswith("."):
                    sub_dirs.append((item_fid, path.rstrip("/") + "/" + name))
                continue
            alive.add(item_fid)
            if not is_video_file(name):
                continue
            size = int(item.get("size") or 0)
            if size <= 0:
                continue
            self.store.upsert_seen(
                fid=item_fid,
                pdir_fid=fid,
                name=name,
                size=size,
                updated_at=int(item.get("updated_at") or 0),
                parent_name=path.rstrip("/").split("/")[-1] or path,
            )

        if not quick_stop:
            result.removed.extend(self.store.mark_missing(fid, alive))

        self.store.save_dir_state(path, fid, total, max_updated)

        for sub_fid, sub_path in sub_dirs:
            self._scan_dir(sub_fid, sub_path, result, depth + 1)
