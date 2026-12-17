"""候选打分：把文件名解析结果与各平台搜索结果对齐"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import List, Optional

from get_danmu.platforms.base import Episode, Media


@dataclass
class MatchResult:
    platform: str
    media: Optional[Media]
    episode: Optional[Episode]
    url: str
    score: float
    detail: str = ""


SPINOFF_WORDS = (
    "特别版", "纯享", "先导", "花絮", "彩蛋", "特辑", "衍生", "开放日", "探班",
    "团综", "纪录片", "解说", "速看", "看点", "精华", "reaction", "回顾", "盘点",
)


def _norm(text):
    if not text:
        return ""
    text = str(text).lower()
    text = re.sub(r"[\s\-_.·:：,，、!！?？'\"“”‘’()（）\[\]【】~～]", "", text)
    return text


def _base_title(text):
    text = _norm(text)
    text = re.sub(r"第[一二三四五六七八九十百\d]{1,3}[季部]", "", text)
    for word in SPINOFF_WORDS:
        text = text.replace(word, "")
    text = re.sub(r"\d+$", "", text)
    return text


def title_similarity(left, right):
    a, b = _base_title(left), _base_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    if len(a) >= 2 and len(b) >= 2 and (a in b or b in a):
        ratio = max(ratio, 0.9)
    return ratio


def score_media(parsed, media):
    """给候选剧集打分，返回 (分数, 说明)"""
    similarity = title_similarity(parsed.title_display, media.title)
    score = similarity * 10.0
    notes = ["标题相似度=%.2f" % similarity]

    if media.aliases:
        alias_best = max(title_similarity(parsed.title_display, alias) for alias in media.aliases)
        if alias_best > similarity:
            score = alias_best * 10.0
            notes.append("别名匹配=%.2f" % alias_best)

    if parsed.year and media.year:
        if parsed.year == media.year:
            score += 2.0
            notes.append("年份一致")
        elif abs(parsed.year - media.year) >= 1:
            score -= 2.0
            notes.append("年份不一致")

    if parsed.season:
        media_season = re.search(r"第([一二三四五六七八九十百\d]{1,3})季", media.title or "")
        if media_season:
            from get_danmu.keywords.parser import cn_to_int
            value = cn_to_int(media_season.group(1))
            if value == parsed.season:
                score += 1.5
                notes.append("季一致")
            elif value:
                score -= 1.0
                notes.append("季不一致")

    is_variety = "综艺" in (media.media_type or "")
    if parsed.episode or parsed.date:
        if is_variety:
            score += 1.0
            notes.append("综艺优先")
        elif media.media_type:
            score -= 0.5

    # 衍生内容（纯享版/特别版/花絮等）没有出现在片名里时重罚
    title_text = media.title or ""
    parsed_text = parsed.title_display or ""
    for word in SPINOFF_WORDS:
        if word in title_text.lower() and word not in parsed_text.lower():
            score -= 4.0
            notes.append("衍生内容扣分:%s" % word)
            break
    return score, " ".join(notes)


def _date_variants(date):
    if not date:
        return []
    if len(date) == 10:
        year, month, day = date.split("-")
        return [
            "%s%s%s" % (year, month, day), "%s-%s-%s" % (year, month, day),
            "%s.%s.%s" % (year, month, day), "%d月%d日" % (int(month), int(day)),
        ]
    month, day = date.split("-")
    return ["%d月%d日" % (int(month), int(day)), "-".join([month, day])]


def _episode_part(title):
    """提取标题里紧跟在“第N期/集”后的上/中/下标记"""
    if not title:
        return ""
    match = re.search(
        r"第[一二三四五六七八九十百\d]{1,4}\s*[期集话回课弹]\s*[（(\-—：:\s]*([上中下])",
        title,
    )
    if match:
        return match.group(1)
    for part in ("上", "中", "下"):
        if ("(%s)" % part) in title or ("（%s）" % part) in title:
            return part
    return ""


def score_episode(parsed, episode):
    """给单集打分，命中集数/期数/日期得高分"""
    title = episode.title or ""
    norm = _norm(title)
    score = 0.0
    notes = []

    if parsed.episode:
        from get_danmu.keywords.parser import cn_to_int
        # 1) 平台官方集号字段最可信
        if episode.index is not None and episode.index == parsed.episode:
            score = 1.0
            notes.append("官方集号命中")
        # 2) 标题里的“第N期/集”：越靠前越可信，出现在句中/句尾的多为描述性文字
        match = re.search(r"第([一二三四五六七八九十百\d]{1,4})[期集话]", title)
        if match:
            value = cn_to_int(match.group(1))
            pos_ratio = match.start() / max(len(title), 1)
            if value == parsed.episode:
                title_score = 1.0 if pos_ratio < 0.4 else 0.4
                if title_score > score:
                    score = title_score
                    notes.append("期数命中" if pos_ratio < 0.4 else "期数弱命中")
            elif value and score == 0:
                score = 0.05
        elif score == 0:
            if re.search(r"[_\s\-]0*%d$" % parsed.episode, title) or \
                    re.search(r"\bE0*%d\b" % parsed.episode, title, re.I):
                score = 0.9
                notes.append("结尾集号命中")

    if parsed.date:
        stage = str(episode.extra.get("stage") or "")
        for variant in _date_variants(parsed.date):
            if stage and variant == stage:
                score = max(score, 1.0)
                notes.append("播出日期命中")
                break
            if _norm(variant) and _norm(variant) in norm:
                score = max(score, 1.0)
                notes.append("日期命中")
                break
        else:
            publish = str(episode.extra.get("publish_date") or "")
            if publish and parsed.date in publish:
                score = max(score, 0.95)
                notes.append("发布时间命中")

    # 上下半场必须在日期加分之后判断：同一天更新的“上/下”两期标题日期一致，
    # 否则只靠日期都会被抬到同分，导致上期误配下期。
    if parsed.part and score > 0:
        ep_part = _episode_part(title)
        if ep_part:
            if ep_part == parsed.part:
                score = min(1.4, score + 0.25)
                notes.append("上下半场命中")
            else:
                score = max(0.0, score - 0.5)
                notes.append("上下半场不符")
        elif parsed.part in title:
            score = min(1.4, score + 0.25)
            notes.append("上下半场命中")

    if not parsed.episode and not parsed.date:
        score = 0.5
        notes.append("无集期信息取首集")

    chapter = str(episode.extra.get("chapter") or "")
    if chapter and chapter in (parsed.tags or []):
        score = min(1.4, score + 0.2)
        notes.append("栏目标签命中:%s" % chapter)

    # 文件名里带具体描述（如“课间游戏：混战现场…”）时，必须与单集标题相符，
    # 否则同集号的正片/衍生集会被错配。
    subtitle = _norm(getattr(parsed, "subtitle", "") or "")
    if len(subtitle) >= 4:
        ep_norm = _norm(title)
        matched = bool(ep_norm) and (
            subtitle in ep_norm or ep_norm in subtitle
            or SequenceMatcher(None, subtitle, ep_norm).ratio() >= 0.55
        )
        if matched:
            score = min(1.4, score + 0.3)
            notes.append("副标题命中")
        else:
            score = 0.0
            notes.append("副标题不符")

    return score, " ".join(notes)


def pick_best(parsed, candidates: List[Media], episode_map):
    """在多平台候选中选出最优 (剧集, 单集) 组合

    episode_map: {media_id: [Episode, ...]}
    """
    best = None
    for media in candidates:
        media_score, media_note = score_media(parsed, media)
        episodes = episode_map.get((media.platform, media.media_id)) or []
        best_episode = None
        episode_score = 0.0
        episode_note = "无分集"
        for episode in episodes:
            value, note = score_episode(parsed, episode)
            if value > episode_score:
                episode_score, best_episode, episode_note = value, episode, note
        if best_episode is None and episodes:
            if not parsed.episode and not parsed.date:
                best_episode = episodes[0]
                episode_score = 0.4
                episode_note = "单片取首个"
            else:
                episode_note = "未命中目标集期"
                continue

        if not best_episode or not best_episode.url:
            continue

        total = media_score + episode_score * 6.0
        detail = "%s | %s | %s" % (media_note, episode_note, media.title)
        if best is None or total > best.score:
            best = MatchResult(
                platform=media.platform,
                media=media,
                episode=best_episode,
                url=best_episode.url if best_episode else "",
                score=total,
                detail=detail,
            )
    return best
