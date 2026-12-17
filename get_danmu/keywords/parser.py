"""网盘文件名解析：从混乱命名中抽取剧名/季/集期/日期/版本标签"""

import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import List, Optional

# 画质/编码/音轨/来源/字幕等无关标签
QUALITY_TOKENS = {
    "4k", "8k", "2160p", "1080p", "720p", "480p", "uhd", "hdr", "hdr10", "dv", "dovi",
    "60fps", "50fps", "30fps", "hevc", "h265", "h264", "x265", "x264", "avc", "av1",
    "10bit", "8bit", "web-dl", "webdl", "webrip", "web", "bluray", "blu-ray", "bdrip",
    "hdtv", "remux", "ddp", "ddp5.1", "dd5.1", "aac", "ac3", "eac3", "flac", "truehd",
    "atmos", "dts", "hq", "hd", "hmax", "sdr", "imax", "hires", "无损",
    "国语", "粤语", "英语", "日语", "韩语", "中字", "简中", "繁中", "简繁", "内封",
    "内嵌", "外挂", "双字", "官中", "无字", "中英", "中英双字", "杜比", "杜比视界",
    "杜比全景声", "高清", "超清", "蓝光", "原盘", "珍藏版", "修复版", "完整版",
    "加长版", "导演剪辑版", "高码", "低码", "无水印", "去水印", "mp4", "mkv",
}

# 与集期相关、需要保留下来参与匹配的运营标签
EXTRA_TAGS = {
    "超前点播", "超前", "纯享", "加更", "会员版", "vip", "预告", "花絮", "彩蛋",
    "番外", "先导片", "先导", "正片", "未播", "衍生", "解说", "速看", "看点",
    "精华", "特辑", "上", "中", "下", "全集", "完结",
}

PART_WORDS = ("上", "中", "下")

_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def cn_to_int(text):
    """中文数字转 int，支持 十二 / 二十三 / 一百零五 等写法"""
    if not text:
        return None
    text = text.strip()
    if text.isdigit():
        return int(text)
    total = 0
    current = 0
    for char in text:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char in _CN_UNITS:
            total += (current or 1) * _CN_UNITS[char]
            current = 0
        else:
            return None
    return total + current


def normalize(text):
    """全角转半角、去 emoji/控制符、统一空白"""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text)
    chars = []
    for char in text:
        category = unicodedata.category(char)
        if category in ("So", "Sk", "Cs", "Co", "Cn"):
            continue
        if category in ("Cc", "Cf"):
            chars.append(" ")
            continue
        chars.append(char)
    text = "".join(chars)
    text = text.replace("·", " ").replace("｜", " ").replace("|", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _split_tokens(text):
    text = re.sub(r"[\[\]【】()（）{}<>《》\"'`,，、;；]", " ", text)
    text = re.sub(r"[._+\-/\\~—]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return [token for token in text.split(" ") if token]


def _is_group_token(token):
    """识别压制组/字幕组等纯大写英文标签"""
    if not re.fullmatch(r"[A-Za-z0-9@#]{2,12}", token):
        return False
    letters = [c for c in token if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def _clean_title(tokens):
    """把 token 序列整理成剧名"""
    words = []
    for token in tokens:
        lower = token.lower()
        if lower in QUALITY_TOKENS or lower in EXTRA_TAGS or _is_group_token(token):
            continue
        words.append(token)
    title = "".join(words)
    return title.strip()


@dataclass
class ParsedName:
    stem: str
    folder: str
    title: str
    title_display: str
    season: Optional[int] = None
    episode: Optional[int] = None
    part: Optional[str] = None
    date: Optional[str] = None
    year: Optional[int] = None
    subtitle: str = ""
    tags: List[str] = field(default_factory=list)
    queries: List[str] = field(default_factory=list)

    def episode_label(self):
        parts = []
        if self.season:
            parts.append("第%d季" % self.season)
        if self.episode:
            parts.append("第%d期" % self.episode)
        if self.part:
            parts.append(self.part)
        if self.date:
            parts.append(self.date)
        return " ".join(parts)


_SEASON_PATTERNS = [
    (re.compile(r"第([一二三四五六七八九十百\d]{1,3})季"), "cn"),
    (re.compile(r"\bS(?:eason)?\s*0*(\d{1,2})\b", re.I), "num"),
    (re.compile(r"第([一二三四五六七八九十百\d]{1,3})部"), "cn"),
]
_EPISODE_PATTERNS = [
    (re.compile(r"第([一二三四五六七八九十百\d]{1,4})\s*(期|集|话|回|课|弹)([上中下])?"), "cn"),
    (re.compile(r"\bS(\d{1,2})E(\d{1,4})\b", re.I), "se"),
    (re.compile(r"\bEP?\s*0*(\d{1,4})\b", re.I), "num"),
    (re.compile(r"更新至\s*0*(\d{1,4})"), "num"),
]
_DATE_PATTERN = re.compile(r"(20\d{2})[.\-年]?(\d{1,2})[.\-月]?(\d{1,2})日?")
_SHORT_DATE_PATTERN = re.compile(r"(?<!\d)(\d{1,2})[.\-](\d{1,2})(?!\d)")


def _extract(text):
    """从一个名字里抽取季/集期/日期/标题"""
    result = {
        "title": "",
        "title_base": "",
        "season": None,
        "episode": None,
        "part": None,
        "date": None,
        "year": None,
        "subtitle": "",
        "tags": [],
    }
    if not text:
        return result

    working = text
    cut_positions = []

    for pattern, kind in _SEASON_PATTERNS:
        match = pattern.search(working)
        if not match:
            continue
        value = cn_to_int(match.group(1)) if kind == "cn" else int(match.group(1))
        if value is not None:
            result["season"] = value
            cut_positions.append(match.start())
        break

    for pattern, kind in _EPISODE_PATTERNS:
        match = pattern.search(working)
        if not match:
            continue
        if kind == "se":
            result["season"] = int(match.group(1))
            result["episode"] = int(match.group(2))
        elif kind == "cn":
            result["episode"] = cn_to_int(match.group(1))
            if match.lastindex and match.lastindex >= 3 and match.group(3):
                result["part"] = match.group(3)
        else:
            result["episode"] = int(match.group(1))
        cut_positions.append(match.start())
        break

    match = _DATE_PATTERN.search(working)
    if match:
        year, month, day = match.group(1), match.group(2), match.group(3)
        try:
            month_i, day_i = int(month), int(day)
            if 1 <= month_i <= 12 and 1 <= day_i <= 31:
                result["date"] = "%s-%02d-%02d" % (year, month_i, day_i)
                result["year"] = int(year)
                cut_positions.append(match.start())
        except ValueError:
            pass
    else:
        match = _SHORT_DATE_PATTERN.search(working)
        if match:
            month_i, day_i = int(match.group(1)), int(match.group(2))
            if 1 <= month_i <= 12 and 1 <= day_i <= 31:
                result["date"] = "%02d-%02d" % (month_i, day_i)
                cut_positions.append(match.start())

    cut = min(cut_positions) if cut_positions else len(working)
    head = working[:cut]
    result["title"] = _clean_title(_split_tokens(head))
    result["title_base"] = re.sub(
        r"第[一二三四五六七八九十百\d]{1,3}(季|部)$", "", result["title"]
    ).strip()

    # 去掉日期、季/集期标记后剩下的描述性文字，用于区分同期不同栏目（衍生/游戏/喜脑王等）
    tail = working[cut:]
    tail = _DATE_PATTERN.sub(" ", tail)
    tail = _SHORT_DATE_PATTERN.sub(" ", tail)
    for pattern, _kind in _SEASON_PATTERNS:
        tail = pattern.sub(" ", tail)
    for pattern, _kind in _EPISODE_PATTERNS:
        tail = pattern.sub(" ", tail)
    result["subtitle"] = _clean_title(_split_tokens(tail))

    result["tags"] = [tag for tag in EXTRA_TAGS if tag in working and tag not in PART_WORDS]
    if result["part"]:
        result["tags"].append(result["part"])
    return result


def _strip_noise(stem):
    tokens = _split_tokens(stem)
    kept = [t for t in tokens if t.lower() not in QUALITY_TOKENS]
    return " ".join(kept)


def parse_media_name(filename, folder_name=""):
    """解析视频文件名与所属文件夹名，生成搜索关键词"""
    stem = os.path.splitext(os.path.basename(filename or ""))[0]
    stem = normalize(stem)
    folder_raw = normalize(folder_name or "")

    folder_info = _extract(folder_raw)
    file_info = _extract(stem)

    title_display = folder_info["title"] or file_info["title"] or stem
    title = folder_info["title_base"] or file_info["title_base"] or title_display

    # 文件夹名通常比文件名更可信（剧集打包常见“某剧 第二季/S01E05”混用）
    season = folder_info["season"] if folder_info["season"] is not None else file_info["season"]
    episode = file_info["episode"] if file_info["episode"] is not None else folder_info["episode"]
    part = file_info["part"] or folder_info["part"]
    date = file_info["date"] or folder_info["date"]
    year = folder_info["year"] or file_info["year"]

    parsed = ParsedName(
        stem=stem,
        folder=folder_raw,
        title=title,
        title_display=title_display,
        season=season,
        episode=episode,
        part=part,
        date=date,
        year=year,
        subtitle=file_info["subtitle"],
        tags=file_info["tags"],
    )

    queries = []
    full = " ".join(x for x in [title_display, _strip_noise(stem)] if x).strip()
    full = re.sub(r"\s+", " ", full)
    if full:
        queries.append(full)

    base = title_display
    has_season_hint = bool(re.search(r"第[一二三四五六七八九十百\d]{1,3}季|s\d{1,2}$|\d$", base.lower()))
    if season and not has_season_hint:
        base = "%s 第%d季" % (base, season)
    if base and base not in queries:
        queries.append(base)

    if date:
        with_date = "%s %s" % (title_display, date)
        if with_date not in queries:
            queries.append(with_date)
    if episode:
        with_ep = "%s 第%d期" % (title_display, episode)
        if with_ep not in queries:
            queries.append(with_ep)

    parsed.queries = queries
    return parsed
