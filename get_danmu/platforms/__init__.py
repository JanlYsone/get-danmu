"""各平台实现集合与工厂"""

from get_danmu.platforms.base import BasePlatform, Episode, Media, PlatformError
from get_danmu.platforms.iqiyi import IqiyiPlatform
from get_danmu.platforms.mgtv import MgtvPlatform
from get_danmu.platforms.tencent import TencentPlatform
from get_danmu.platforms.youku import YoukuPlatform

PLATFORM_CLASSES = {
    "tencent": TencentPlatform,
    "iqiyi": IqiyiPlatform,
    "youku": YoukuPlatform,
    "mgtv": MgtvPlatform,
}

DISPLAY_NAMES = {key: cls.display for key, cls in PLATFORM_CLASSES.items()}


def build_platforms(names=None, proxy=None, cookie="", timeout=15):
    """按名字构建平台实例，默认四家全开"""
    selected = names or list(PLATFORM_CLASSES.keys())
    platforms = []
    for name in selected:
        cls = PLATFORM_CLASSES.get(name)
        if not cls:
            continue
        platforms.append(cls(proxy=proxy, cookie=cookie, timeout=timeout))
    return platforms


__all__ = [
    "BasePlatform", "Episode", "Media", "PlatformError",
    "PLATFORM_CLASSES", "DISPLAY_NAMES", "build_platforms",
]
