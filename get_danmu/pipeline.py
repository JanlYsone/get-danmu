"""夸克网盘 -> 弹幕 xml 的全流程编排"""

import logging
import os
import tempfile
import time

from get_danmu.core import DanmuGetter
from get_danmu.keywords.parser import parse_media_name
from get_danmu.matcher import pick_best, score_media
from get_danmu.platforms.base import PlatformError

log = logging.getLogger("get_danmu.pipeline")


class DanmuPipeline:
    """扫描 -> 解析 -> 四平台匹配 -> 抓取 xml -> 回传网盘"""

    def __init__(self, scanner, client, store, platforms, cookie_path=None,
                 dry_run=False, candidates_per_platform=2, max_candidates=6):
        self.scanner = scanner
        self.client = client
        self.store = store
        self.platforms = platforms
        self.platform_map = {p.name: p for p in platforms}
        self.cookie_path = cookie_path
        self.dry_run = dry_run
        self.candidates_per_platform = candidates_per_platform
        self.max_candidates = max_candidates

    # ---------------- 主流程 ----------------
    def run_once(self):
        result = self.scanner.scan_once()
        stats = {
            "dirs": result.dirs_scanned,
            "removed": len(result.removed),
            "new": len(result.new_files),
            "done": 0,
            "skipped": 0,
            "failed": 0,
        }
        log.info(
            "扫描完成：目录 %d 个，新增待处理 %d 个，网盘侧删除 %d 个（全量扫描=%s）",
            stats["dirs"], stats["new"], stats["removed"], result.full_scan,
        )
        for record in result.new_files:
            outcome = self.process(record)
            stats[outcome] = stats.get(outcome, 0) + 1
        return stats

    def process(self, record):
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
            self.client.upload_bytes(xml_name, data, pdir_fid=record["pdir_fid"])
            self.store.mark_done(
                record["fid"], keyword=parsed.title_display, platform=best.platform,
                episode_url=best.url, xml_name=xml_name,
            )
            log.info("  已生成并上传 %s（%d 字节）", xml_name, len(data))
            return "done"
        except Exception as exc:  # 单文件失败不影响后续
            self.store.mark_failed(record["fid"], exc)
            log.exception("  处理失败: %s -> %s", name, exc)
            return "failed"

    # ---------------- 内部步骤 ----------------
    def _collect_candidates(self, parsed):
        """四平台并行搜索，按打分保留候选"""
        candidates = []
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
            candidates.extend(top)
        return candidates[:self.max_candidates]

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
