"""Describe preserved source URLs without claiming that remote works still exist."""
import re
from urllib.parse import urlsplit


def _urls(record):
    values = [record.get("url"), record.get("source_url")]
    extra = record.get("platform_links") or []
    if isinstance(extra, list):
        values.extend(extra)
    if record.get("category") == "published":
        for label, url in re.findall(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", str(record.get("body") or "")):
            if any(word in label for word in ("抖音作品", "小红书作品", "笔记数据详情", "作品后台", "本人创作者后台", "笔记后台")):
                values.append(url)
    return values


def _douyin_private(record):
    title = str(record.get("title") or "")
    if re.search(r"抖音[^）)]*(?:自见|私密|仅自己)", title):
        return True
    text = str(record.get("body") or "")
    start = re.search(r"(?m)^(?:\*\*抖音\*\*|## 抖音)(?:\s|$)", text)
    if not start:
        return False
    section = re.split(r"(?m)^(?:##\s|\*\*小红书\*\*)", text[start.end():], maxsplit=1)[0][:650]
    return bool(re.search(r"(?:状态|视频[^\n]*·)[^\n]{0,45}(?:自见|私密|仅自己)", section))


def source_links(record):
    """Return supplied links, normalized only when platform and identity are known.

    ``availability`` describes local evidence and authentication requirements.
    An ``unverified`` public URL may be gone or access-restricted on the platform.
    No remote reachability is implied by parsing it successfully.
    """
    result, seen = [], set()
    private_douyin = _douyin_private(record)
    for value in _urls(record):
        if not isinstance(value, str):
            continue
        original = value.strip().strip("<>")
        try:
            parts = urlsplit(original)
            host = (parts.hostname or "").lower()
        except ValueError:
            continue
        if parts.scheme not in ("https", "http") or not host or parts.username or parts.password:
            continue
        url = original
        kind, label = "reference", "打开来源链接"
        availability = "unverified"
        notice = "链接来自原始资料，当前可访问性尚未核验。"
        if host in ("www.douyin.com", "douyin.com", "www.iesdouyin.com", "iesdouyin.com"):
            work = re.search(r"/(?:share/)?(video|note)/(\d+)(?:/|$)", parts.path)
            if work:
                url = "https://www.douyin.com/" + work.group(1) + "/" + work.group(2)
                kind, label = "public_work", "打开抖音作品链接"
                if private_douyin:
                    availability = "historical_private"
                    notice = "本地记录标注该抖音作品曾为自见或私密，公开入口可能无法观看。"
                else:
                    notice = "来源保留的抖音作品链接，当前是否可观看尚未核验。"
        elif host == "v.douyin.com":
            kind, label = "share_link", "打开抖音分享链接"
        elif host == "creator.douyin.com":
            kind, label, availability = "creator_backend", "抖音本人后台", "login_required"
            notice = "这是本人创作者后台入口，需要对应账号登录。"
            if private_douyin:
                notice += "本地历史记录标注该作品为自见。"
        elif host == "creator.xiaohongshu.com":
            kind, label, availability = "creator_backend", "小红书本人后台", "login_required"
            notice = "这是笔记数据后台入口，需要对应账号登录。"
        elif host in ("www.xiaohongshu.com", "xiaohongshu.com", "xhslink.com", "www.xhslink.com"):
            kind, label = "public_work", "打开小红书笔记链接"
            notice = "来源保留的小红书入口，可能需要登录；当前可访问性尚未核验。"
        elif host in ("biji.com", "www.biji.com"):
            if parts.path.startswith("/mine/"):
                kind, label, availability = "personal_note", "打开得到笔记", "login_required"
                notice = "这是个人笔记入口，需要笔记所属账号登录。"
            else:
                kind, label = "note_link", "打开得到笔记链接"
        elif host in ("flomoapp.com", "v.flomoapp.com", "www.flomoapp.com"):
            kind, label, availability = "personal_note", "打开浮墨笔记", "login_required"
            notice = "这是笔记来源入口，可能需要所属账号登录。"
        if url in seen:
            continue
        seen.add(url)
        result.append({"url": url, "label": label, "kind": kind, "availability": availability,
                       "notice": notice, "original_url": original})
    from settings import PROJECTS
    own_creators = PROJECTS
    own_published = (record.get("category") == "published" and record.get("owner") == "self"
                     and record.get("project") in own_creators
                     and record.get("creator") == own_creators[record["project"]])
    has_douyin = any((urlsplit(link["url"]).hostname or "").lower() in
                     ("www.douyin.com", "douyin.com", "creator.douyin.com") for link in result)
    management = "https://creator.douyin.com/creator-micro/content/manage"
    if own_published and has_douyin and management not in seen:
        result.append({"url": management, "label": "抖音作品管理（本人账号）",
                       "kind": "creator_management", "availability": "login_required",
                       "notice": "这是本人作品管理列表，需要对应账号登录，可按资料中的原题回查。",
                       "original_url": management,
                       "provenance": "本地平台数据来源登记中的官方作品管理入口"})
    return result
