"""夸克网盘 -> 弹幕 xml 的全流程编排"""

import logging
import os
import re
import tempfile
import threading
import time

from get_danmu.core import DanmuGetter
from get_danmu.keywords.parser import parse_media_name
from get_danmu.matcher import pick_best, score_media
from get_danmu.platforms.base import Episode, PlatformError

log = logging.getLogger("get_danmu.pipeline")

# 首轮抓取后延迟重抓的档位（秒）：T+1/2/4/6/8/10/12/24h
REFRESH_DELAYS = (
    1 * 3600, 2 * 3600, 4 * 3600, 6 * 3600,
    8 * 3600, 10 * 3600, 12 * 3600, 24 * 3600,
)
REFRESH_STABLE_STOP = 2
REFRESH_PER_RUN = 3


def _count_danmu(data):
    return data.count(b"<d p=")


def _materially_more(old_count, new_count):
    if new_count <= old_count:
        return False
    if old_count <= 0:
        return True
    return new_count - old_count >= max(20, int(old_count * 0.1))


def _vid_from_url(url):
    match = re.search(r"/([A-Za-z0-9]{6,})\.html", url or "")
    return match.group(1) if match else None


def _to_int(value):
    try:
        return int(float(value)) if value not in (None, "") else 0
    except (TypeError, ValueError):
        return 0


class DanmuPipeline:
    """扫描 -> 解析 -> 四平台匹配 -> 抓取 xml -> 回传网盘"""

    def __init__(self, scanner, client, store, platforms, cookie_path=None,
                 dry_run=False, candidates_per_platform=2, max_candidates=6,
                 refresh_delays=None, refresh_per_run=REFRESH_PER_RUN):
        self.scanner = scanner
        self.client = client
        self.store = store
        self.platforms = platforms
        self.platform_map = {p.name: p for p in platforms}
        self._lock = threading.RLock()
        self.cookie_path = cookie_path
        self.dry_run = dry_run
        self.candidates_per_platform = candidates_per_platform
        self.max_candidates = max_candidates
        self.refresh_delays = tuple(refresh_delays if refresh_delays is not None else REFRESH_DELAYS)
        self.refresh_per_run = refresh_per_run
        if store is not None and hasattr(store, "backfill_refresh"):
            store.backfill_refresh(self.refresh_delays)

    # ---------------- 主流程 ----------------
    def run_once(self):
        with self._lock:
            return self._run_once_locked()

    def _run_once_locked(self):
        result = self.scanner.scan_once()
        stats = {
            "dirs": result.dirs_scanned,
            "removed": len(result.removed),
            "new": len(result.new_files),
            "done": 0,
            "skipped": 0,
            "failed": 0,
            "refreshed": 0,
            "refresh_failed": 0,
            "refresh_skipped": 0,
        }
        log.info(
            "扫描完成：目录 %d 个，新增待处理 %d 个，网盘侧删除 %d 个（全量扫描=%s）",
            stats["dirs"], stats["new"], stats["removed"], result.full_scan,
        )
        for record in result.new_files:
            outcome = self.process(record)
            stats[outcome] = stats.get(outcome, 0) + 1
        if self.refresh_delays and self.store is not None:
            for record in self.store.due_refreshes(limit=self.refresh_per_run):
                outcome = self.refresh(record)
                stats[outcome] = stats.get(outcome, 0) + 1
        return stats

    def process(self, record):
        with self._lock:
            return self._process_locked(record)

    def _process_locked(self, record):
        name = record["name"]
        stem = os.path.splitext(name)[0]
        parsed = parse_media_name(name, record.get("parent_name") or "")
        log.info(
            "处理文件: %s | 剧名=%s 季=%s 期=%s 日期=%s 标签=%s",
            name, parsed.title_display, parsed.season, parsed.episode, parsed.date, parsed.tags,
        )

        candidates = self._collect_candidates(parsed)
        if not candidates:
            self.store.mark_failed(record["fid"], "四平台均未搜索到候选")
            log.warning("  未找到候选: %s", name)
            return "failed"

        episode_map = self._fetch_episodes(candidates, parsed)
        best = pick_best(parsed, candidates, episode_map)
        if not best or not best.url:
            self.store.mark_failed(record["fid"], "候选均未能定位到具体剧集页")
            log.warning("  未能定位剧集页: %s", name)
            return "failed"

        log.info(
            "  命中 %s | 分数 %.2f | %s | %s",
            best.platform, best.score, best.detail, best.url,
        )

        if self.dry_run:
            self.store.set_state(
                record["fid"], "new", keyword=parsed.title_display,
                platform=best.platform, episode_url=best.url,
                message="dry-run 未写入",
            )
            return "skipped"

        try:
            data = self._fetch_danmaku(best.url, stem, best.episode)
            xml_name = stem + ".xml"
            xml_fid = self.client.upload_bytes(xml_name, data, pdir_fid=record["pdir_fid"])
            episode_extra = getattr(best.episode, "extra", {}) or {}
            next_refresh = None
            if self.refresh_delays:
                next_refresh = int(time.time()) + self.refresh_delays[0]
            self.store.mark_done(
                record["fid"], keyword=parsed.title_display, platform=best.platform,
                episode_url=best.url, xml_name=xml_name, xml_fid=xml_fid,
                xml_size=len(data), danmu_count=_count_danmu(data),
                duration=_to_int(episode_extra.get("duration")),
                next_refresh_at=next_refresh,
            )
            log.info("  已生成并上传 %s（%d 字节）", xml_name, len(data))
            return "done"
        except Exception as exc:  # 单文件失败不影响后续
            self.store.mark_failed(record["fid"], exc)
            log.exception("  处理失败: %s -> %s", name, exc)
            return "failed"

    # ---------------- 内部步骤 ----------------
    def _collect_candidates(self, parsed):
        """四平台并行搜索，按打分保留候选；各平台候选轮询入选，避免后位平台被截断"""
        per_platform = []
        for platform in self.platforms:
            medias = []
            seen = set()
            for query in parsed.queries[:2]:
                try:
                    found = platform.search(query)
                except PlatformError as exc:
                    log.warning("  %s 搜索失败: %s", platform.display, exc)
                    continue
                except Exception as exc:
                    log.warning("  %s 搜索异常: %s", platform.display, exc)
                    continue
                for media in found:
                    key = (media.platform, media.media_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    medias.append(media)
                if len(medias) >= 12:
                    break

            scored = sorted(
                ((score_media(parsed, media)[0], media) for media in medias),
                key=lambda item: item[0], reverse=True,
            )
            top = [media for score, media in scored[:self.candidates_per_platform] if score > 0]
            if top:
                log.info("  %s 候选: %s", platform.display, " / ".join(m.title for m in top))
            per_platform.append(top)

        candidates = []
        depth = 0
        while len(candidates) < self.max_candidates:
            added = False
            for top in per_platform:
                if depth < len(top):
                    candidates.append(top[depth])
                    added = True
                    if len(candidates) >= self.max_candidates:
                        break
            if not added:
                break
            depth += 1
        return candidates

    def _fetch_episodes(self, candidates, parsed):
        episode_map = {}
        for media in candidates:
            platform = self.platform_map.get(media.platform)
            if not platform:
                continue
            try:
                if media.platform == "youku":
                    episodes = platform.episodes(media, parsed.episode_label())
                else:
                    episodes = platform.episodes(media)
            except Exception as exc:
                log.warning("  %s 分集获取失败: %s", media.title, exc)
                episodes = []
            episode_map[(media.platform, media.media_id)] = episodes
        return episode_map

    def _fetch_danmaku(self, url, stem, episode=None):
        extra = getattr(episode, "extra", {}) or {}
        duration_hint = extra.get("duration")
        try:
            duration_hint = int(duration_hint) if duration_hint else None
        except (TypeError, ValueError):
            duration_hint = None
        with tempfile.TemporaryDirectory() as work_dir:
            getter = DanmuGetter(
                url=url, cookie_path=self.cookie_path,
                vid_hint=extra.get("vid"), duration_hint=duration_hint,
            )
            getter.set_data_type("xml")
            getter.set_save_path(work_dir)
            getter.set_output_filename(stem)
            result = getter.run()
            with open(result["save_path"], "rb") as handle:
                return handle.read()

    # ---------------- 延迟刷新 ----------------
    def refresh(self, record):
        with self._lock:
            return self._refresh_locked(record)

    def _refresh_locked(self, record):
        """到期重抓弹幕：明显变多才覆盖原 xml，连续无增长或档位用尽即停止"""
        fid = record["fid"]
        name = record["name"]
        stem = os.path.splitext(name)[0]
        xml_name = record.get("xml_name") or (stem + ".xml")
        url = record.get("episode_url") or ""
        xml_size = int(record.get("xml_size") or 0)
        old_count = int(record.get("danmu_count") or 0)
        now = int(time.time())
        base = int(record.get("refresh_base_at") or record.get("processed_at") or now)
        attempts = int(record.get("refresh_attempts") or 0) + 1
        stable = int(record.get("refresh_stable") or 0)

        if not url:
            self.store.update_fields(
                fid, refresh_attempts=attempts, next_refresh_at=None,
                last_refresh_at=now, message="缺少来源地址，已停止刷新",
            )
            log.warning("  刷新跳过（缺少来源地址）: %s", name)
            return "refresh_skipped"

        episode = Episode(
            index=None, title="", url=url,
            extra={"vid": _vid_from_url(url), "duration": int(record.get("duration") or 0)},
        )
        log.info("刷新弹幕: %s | 当前 %d 条 | %s", name, old_count, url)
        try:
            data = self._fetch_danmaku(url, stem, episode)
        except Exception as exc:
            log.warning("  刷新抓取失败: %s -> %s", name, exc)
            self._reschedule_refresh(fid, base, attempts, stable, now, xml_size=xml_size)
            return "refresh_failed"

        new_count = _count_danmu(data)
        if _materially_more(old_count, new_count):
            try:
                xml_fid = self.client.upload_bytes(xml_name, data, pdir_fid=record["pdir_fid"])
            except Exception as exc:
                log.warning("  刷新上传失败: %s -> %s", name, exc)
                self._reschedule_refresh(fid, base, attempts, stable, now, xml_size=xml_size)
                return "refresh_failed"
            self._reschedule_refresh(
                fid, base, attempts, 0, now,
                xml_fid=xml_fid, xml_size=len(data), danmu_count=new_count,
            )
            log.info("  已刷新并覆盖 %s：弹幕 %d → %d 条（%d 字节）", xml_name, old_count, new_count, len(data))
            return "refreshed"

        stable += 1
        self._reschedule_refresh(fid, base, attempts, stable, now, xml_size=xml_size)
        log.info("  弹幕未明显增长（%d → %d 条），保留原文件", old_count, new_count)
        return "refreshed"

    def _reschedule_refresh(self, fid, base, attempts, stable, now, **fields):
        next_at = None
        if stable < REFRESH_STABLE_STOP:
            while attempts < len(self.refresh_delays):
                candidate = base + self.refresh_delays[attempts]
                if candidate > now:
                    next_at = candidate
                    break
                attempts += 1
        self.store.update_fields(
            fid, refresh_attempts=attempts, refresh_stable=stable,
            next_refresh_at=next_at, last_refresh_at=now, **fields
        )


    # ---------------- 手动拉取 ----------------
    def manual_fetch(self, fid):
        """手动拉取指定文件的弹幕：已匹配过的沿用剧集地址，否则走完整匹配流程"""
        with self._lock:
            record = self.store.get(fid)
            if not record:
                return {"ok": False, "action": "missing", "message": "未找到该文件记录"}
            if record.get("state") == "removed":
                return {"ok": False, "action": "removed", "message": "文件已不在监听目录中"}
            if record.get("episode_url"):
                return self._manual_refetch(record)
            outcome = self.process(record)
            updated = self.store.get(fid) or record
            if outcome == "done":
                count = int(updated.get("danmu_count") or 0)
                return {
                    "ok": True, "action": "created", "danmu_count": count,
                    "message": "已匹配并上传弹幕：%s（%d 条）" % (updated.get("platform") or "未知平台", count),
                }
            if outcome == "skipped":
                return {"ok": False, "action": "skipped", "message": "当前为 dry-run 模式，未实际写入"}
            return {
                "ok": False, "action": outcome,
                "message": "拉取失败：%s" % (updated.get("message") or "未知原因"),
            }

    def _manual_refetch(self, record):
        fid = record["fid"]
        name = record["name"]
        stem = os.path.splitext(name)[0]
        xml_name = record.get("xml_name") or (stem + ".xml")
        url = record["episode_url"]
        old_count = int(record.get("danmu_count") or 0)
        had_xml = (
            bool(record.get("xml_fid"))
            or int(record.get("xml_size") or 0) > 0
            or record.get("state") == "done"
        )
        episode = Episode(
            index=None, title="", url=url,
            extra={"vid": _vid_from_url(url), "duration": int(record.get("duration") or 0)},
        )
        log.info("手动拉取弹幕: %s | 当前 %d 条 | %s", name, old_count, url)
        try:
            data = self._fetch_danmaku(url, stem, episode)
        except Exception as exc:
            log.warning("  手动拉取失败: %s -> %s", name, exc)
            return {"ok": False, "action": "failed", "message": "抓取弹幕失败：%s" % exc}

        new_count = _count_danmu(data)
        if new_count <= 0:
            if had_xml:
                return {
                    "ok": True, "action": "unchanged", "danmu_count": old_count,
                    "message": "本次抓到 0 条弹幕，保留原文件",
                }
            return {"ok": False, "action": "failed", "message": "未抓取到弹幕（0 条）"}

        if had_xml and old_count > 0 and new_count <= old_count:
            self.store.update_fields(fid, last_refresh_at=int(time.time()))
            message = "弹幕未增加（当前 %d 条，本次抓到 %d 条），保留原文件" % (old_count, new_count)
            log.info("  %s", message)
            return {
                "ok": True, "action": "unchanged", "danmu_count": old_count,
                "message": message,
            }

        try:
            xml_fid = self.client.upload_bytes(xml_name, data, pdir_fid=record["pdir_fid"])
        except Exception as exc:
            log.warning("  手动拉取上传失败: %s -> %s", name, exc)
            return {"ok": False, "action": "failed", "message": "上传到网盘失败：%s" % exc}

        now = int(time.time())
        next_refresh = now + self.refresh_delays[0] if self.refresh_delays else None
        if record.get("state") != "done":
            self.store.mark_done(
                fid, keyword=record.get("keyword"), platform=record.get("platform"),
                episode_url=url, xml_name=xml_name, xml_fid=xml_fid,
                xml_size=len(data), danmu_count=new_count,
                duration=int(record.get("duration") or 0), next_refresh_at=next_refresh,
            )
        else:
            self.store.update_fields(
                fid, xml_name=xml_name, xml_fid=xml_fid, xml_size=len(data),
                danmu_count=new_count, message=None,
                refresh_base_at=now, refresh_attempts=0, refresh_stable=0,
                next_refresh_at=next_refresh, last_refresh_at=now,
            )
        size_kb = len(data) / 1024.0
        if old_count > 0:
            message = "已更新弹幕：%d → %d 条（%.1f KB）" % (old_count, new_count, size_kb)
        else:
            message = "已拉取并覆盖弹幕：%d 条（%.1f KB）" % (new_count, size_kb)
        log.info("  %s", message)
        return {
            "ok": True, "action": "updated", "danmu_count": new_count,
            "old_count": old_count, "message": message,
        }


def watch_forever(pipeline, interval=300):
    """常驻轮询模式"""
    log.info("进入监听模式，间隔 %d 秒，Ctrl+C 退出", interval)
    while True:
        started = time.time()
        try:
            pipeline.run_once()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            log.exception("本轮扫描异常: %s", exc)
        elapsed = time.time() - started
        sleep_for = max(5, interval - elapsed)
        log.info("本轮耗时 %.1fs，%.0fs 后进入下一轮", elapsed, sleep_for)
        time.sleep(sleep_for)
