"""Read-only, provenance-preserving material adapter for 创作者's Obsidian vault.

Directory pages stay addressable, but are not material cards.  Tables and
personal collections are split without rewriting their words.
"""
import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

CATEGORY_LABELS = {"peer": "对标账号", "idea": "我的点子", "published": "我的主账号", "resource": "创作资料", "system": "资料目录与维护", "archive": "历史资料"}
from settings import PROJECTS, CONFIG
SNAPSHOT_ROOT = Path(CONFIG['snapshot_root'])


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:20]


def frontmatter(text):
    match = re.match(r'\A---\s*\n(.*?)\n---\s*\n?', text, re.S)
    metadata = {}
    if match:
        for line in match.group(1).splitlines():
            item = re.match(r'([\w-]+):\s*(.*)', line)
            if item:
                metadata[item.group(1)] = item.group(2).strip().strip('"\'')
        text = text[match.end():]
    return metadata, text.strip()


def heading(text, fallback):
    match = re.search(r'^#\s+(.+)$', text, re.M)
    return match.group(1).strip() if match else fallback


def links(text):
    return re.findall(r'\[([^\]]*)\]\(([^)]+)\)', text)


def canonical(url):
    parsed = urlsplit(url)
    if parsed.hostname in ('www.douyin.com', 'douyin.com'):
        match = re.search(r'/(video|note)/(\d+)', parsed.path)
        if match:
            return 'https://www.douyin.com/' + match.group(1) + '/' + match.group(2)
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip('/'), parsed.query, ''))


def original_url(text):
    for label, url in links(text):
        if url.startswith(('https://', 'http://')) and label not in ('得到笔记', '得到采集记录'):
            return canonical(url)
    raw = re.search(r'https?://[^\s)<>]+', text)
    return canonical(raw.group()) if raw else ''


def display_date(text):
    match = re.search(r'(?:20\d{2}[-年])?(\d{1,2})\s*[-月]\s*(\d{1,2})\s*日?(?:\s+(\d{1,2}:\d{2}))?', text)
    if not match:
        return '未获取'
    year = re.search(r'(20\d{2})[-年]', text)
    return f"{year.group(1) if year else '2026'}-{int(match.group(1)):02d}-{int(match.group(2)):02d}" + (' ' + match.group(3) if match.group(3) else '')


def make_record(path, project, title, body, category, *, anchor=None, creator=None, url='', section='', origin='', owner='mixed', text_kind='note', has_transcript=False, meta=None):
    path = Path(path).resolve()
    wid = digest(str(path) if anchor is None else str(path) + '#' + str(anchor))
    kind = 'note'
    if category == 'peer' and url:
        match = re.search(r'https://www\.douyin\.com/(?:video|note)/(\d+)', url)
        if match:
            wid, kind = match.group(1), 'video'
        else:
            wid = digest('url:' + canonical(url))
    label = PROJECTS[project] if category == 'published' else CATEGORY_LABELS[category]
    if project == 'parenting' and category == 'published':
        label = PROJECTS[project]
    record = {
        'key': f'{project}:{kind}:{wid}', 'id': wid, 'project': project, 'kind': kind,
        'title': title, 'creator': creator or ('创作者' if category == 'idea' else label),
        'url': url, 'body': body, 'caption': title, 'published_at': '未获取',
        'captured_at': datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo('Asia/Shanghai')).isoformat(timespec='minutes'),
        'metrics': {key: None for key in ('likes', 'comments', 'favorites', 'shares')},
        'top_comments': [], 'source_path': str(path),
        'provenance': 'Obsidian 原文只读接入；' + (section or path.name),
        'body_status': '本地逐字稿 · 未逐条核片' if has_transcript else '页面摘录与采集记录' if text_kind == 'observation' else '点子原话与原记录' if category == 'idea' else '作品记录 · 含版本与发布边界' if category == 'published' else '笔记原文',
        'notes': '', 'source_url': url, 'category': category, 'category_label': label,
        'section': section, 'origin': origin or 'Obsidian', 'owner': owner,
        'default_visible': category not in ('system', 'archive'), 'text_kind': text_kind,
        'has_transcript': bool(has_transcript), 'vault_source': True, 'vault_file': str(path),
        'source_trace': [{'path': str(path), 'section': section, 'url': url}],
    }
    if anchor is not None:
        record['parent_source_key'] = f'{project}:note:{digest(path)}'
    if meta:
        record['source_status'] = meta.get('status', '未标')
        record['source_type'] = meta.get('type', '未标')
    return record


def _safe_local(url, vault):
    if not url.startswith('file://'):
        return None
    path = Path(unquote(urlsplit(url).path)).resolve()
    if not (path.is_relative_to(vault) or path.is_relative_to(SNAPSHOT_ROOT)):
        return None
    if path.is_symlink() or not path.is_file() or path.suffix.lower() not in ('.json', '.txt', '.md') or path.stat().st_size > 2_000_000:
        return None
    return path


def enrich(record, row, vault):
    """Only an explicitly labelled transcript attachment can become a transcript."""
    evidence = []
    for label, url in links(row):
        local = _safe_local(url, vault)
        if local is None:
            continue
        record['source_trace'].append({'path': str(local), 'label': label})
        if local.suffix == '.txt' and ('逐字' in label or '转写' in label):
            text = local.read_text(errors='replace', encoding="utf-8").strip()
            if text:
                record.update(body=text, text_kind='transcript', has_transcript=True, body_status='本地逐字转写 · 未逐条核片', transcript_source_path=str(local))
                record['provenance'] += '；附件在原笔记明确标为逐字转写'
        elif local.suffix == '.json':
            try:
                data = json.loads(local.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if not isinstance(data, dict):
                continue
            if isinstance(data.get('transcript'), str) and data['transcript'].strip() and not re.match(r'^(?:未获取|待补|待获取)(?:[（(:：]|$)', data['transcript'].strip()):
                record.update(body=data['transcript'].strip(), text_kind='transcript', has_transcript=True, body_status='本地逐字转写 · 未逐条核片', transcript_source_path=str(local))
            elif not record['has_transcript'] and isinstance(data.get('raw_text'), str) and data['raw_text'].strip():
                evidence.append(data['raw_text'].strip())
            creator = data.get('author') or data.get('creator')
            if isinstance(creator, str) and creator.strip():
                record['creator'] = creator.strip()
            for field in ('published_at', 'captured_at'):
                if data.get(field):
                    record[field] = str(data[field])
            snapshot = data.get('interaction_snapshot')
            if isinstance(snapshot, dict):
                for src, dst in [('like', 'likes'), ('comment', 'comments'), ('favorite', 'favorites'), ('share', 'shares')]:
                    if src in snapshot:
                        record['metrics'][dst] = snapshot[src]
            record['evidence_level'] = data.get('evidence_level', '')
            record['retrieval_mode'] = data.get('retrieval_mode', '')
    if evidence and not record['has_transcript']:
        record['body'] += '\n\n采集原记录（非逐字稿）：\n\n' + '\n\n'.join(dict.fromkeys(evidence))
    return record


def personal_origin(path):
    return '浮墨' if '浮墨' in path.name and '备忘录' not in path.name else '得到笔记' if '得到' in path.name else '备忘录' if '备忘录' in path.name and '浮墨' not in path.name else '个人记录'


def personal_cards(path, project, body, meta):
    records = []
    origin = personal_origin(path)
    bullets = re.findall(r'^- \*\*(.+?)\*\*([^\n]*(?:\n(?:[ \t]*\n)*[ \t]+[^\n]*)*)', body, re.M)
    if bullets:
        for bold, tail in bullets:
            title = bold.split('·', 1)[-1].strip() if re.match(r'\d{2}-\d{2}', bold) else bold.strip()
            raw = '- **' + bold + '**' + tail
            url = original_url(raw)
            record = make_record(path, project, title, raw, 'idea', anchor=url or title, creator='创作者', url=url, section=bold, origin=origin, owner='self', meta=meta)
            record['published_at'] = display_date(bold + tail)
            records.append(record)
        return records
    matches = list(re.finditer(r'^#{2,3}\s+(.+)$', body, re.M))
    for i, match in enumerate(matches):
        title = match.group(1).strip()
        raw = body[match.start():matches[i + 1].start() if i + 1 < len(matches) else len(body)].strip()
        if not re.search(r'^>\s*\S', raw, re.M):
            continue
        url = original_url(raw)
        channel = '浮墨' if '浮墨' in title else '备忘录' if '备忘录' in title else origin
        # First quoted line is an existing original utterance, used unchanged as its title.
        quote = re.search(r'^>\s*(.+)$', raw, re.M)
        card_title = quote.group(1).strip() if quote else title
        record = make_record(path, project, card_title, raw, 'idea', anchor=url or title, creator='创作者', url=url, section=title, origin=channel, owner='self', meta=meta)
        record['published_at'] = display_date(title)
        records.append(record)
    return records


def table_cards(path, project, body, vault, meta):
    records, headers, section = [], [], ''
    for line in body.splitlines():
        if line.startswith('## '):
            section = line[3:].strip()
        if not line.startswith('|'):
            continue
        cells = [c.strip().replace('\\|', '|') for c in re.split(r'(?<!\\)\|', line.strip().strip('|'))]
        if all(re.fullmatch(r':?-+:?', c.replace(' ', '')) for c in cells):
            continue
        if not headers or any(c in ('作者', '标题', '标题或摘录', '名称', '可查问题或反馈', '账号 / 材料') for c in cells):
            headers = cells
            continue
        url = original_url(line)
        if not url:
            continue
        # Only source rows, not a research-package account index or maintenance table.
        if '账号 / 材料' in headers or '阅读材料' in section:
            continue
        title = cells[0]
        author_index = next((headers.index(x) for x in ('作者', '来源方') if x in headers), None)
        creator = cells[author_index] if author_index is not None and len(cells) > author_index else '来源方未标'
        host = urlsplit(url).hostname or ''
        peer = any(x in host for x in ('douyin.com', 'xiaohongshu.com', 'bilibili.com', 'youtube.com', 'youtu.be', 'tiktok.com', 'reddit.com')) and '社区提问' not in path.name
        record = make_record(path, project, title, line, 'peer' if peer else 'resource', anchor=url, creator=creator, url=url, section=section or path.stem, origin='Obsidian 收藏与来源', owner='third_party', text_kind='observation', meta=meta)
        enrich(record, line, vault)
        records.append(record)
    return records


def external_bullets(path, project, body, vault, meta):
    records, section = [], ''
    for line in body.splitlines():
        if line.startswith('## '):
            section = line[3:].strip()
        if not line.startswith('- '):
            continue
        url = original_url(line)
        if not url and not links(line):
            continue
        bold = re.match(r'- \*\*(.+?)\*\*', line)
        title = bold.group(1) if bold else re.sub(r'\[.*', '', line[2:]).strip()
        creator = section.split('·')[0].strip() if '·' in section and not section.startswith(('10 月', '11 月')) else '一页枝鸥' if '一页枝鸥' in section else '作者未标'
        if '姜饼瓜瓜用' in line:
            creator = '姜饼瓜瓜'
        record = make_record(path, project, title, line, 'peer', anchor=url or title, creator=creator, url=url, section=section, origin='得到笔记收藏', owner='third_party', text_kind='observation', meta=meta)
        enrich(record, line, vault)
        records.append(record)
    return records


def read_vault(vault_path, project='ai'):
    vault = Path(vault_path).resolve()
    if project not in ('ai', 'parenting'):
        raise ValueError('项目无效。')
    if not vault.is_dir():
        return [], {'files': 0, 'indexed_files': 0, 'material_cards': 0, 'hidden_files': 0, 'active_files': 0, 'previous_indexed_files': 0, 'catalog': []}, ['Obsidian 目录不存在。']
    records, catalog, warnings = [], [], []
    index = vault / '.system/active-index.json'
    previous = set()
    if index.is_file():
        try:
            previous = {e['path'] for e in json.loads(index.read_text(encoding="utf-8")).get('entries', [])}
        except (ValueError, KeyError, OSError):
            warnings.append('旧现行索引不可读，本次按实际文件接入。')
    files = sorted(p for p in vault.rglob('*.md') if not p.is_symlink() and not any(part.startswith('.') for part in p.relative_to(vault).parts))
    for path in files:
        relative = path.relative_to(vault)
        try:
            meta, body = frontmatter(path.read_text(errors='replace', encoding="utf-8"))
        except OSError as exc:
            warnings.append(f'{relative} 无法读取：{exc}')
            catalog.append({'path': str(path), 'relative_path': str(relative), 'status': 'unreadable', 'cards': 0, 'category': 'system'})
            continue
        title = heading(body, path.stem)
        source_type = meta.get('type', '')
        category = 'resource'
        owner = 'mixed'
        children = []
        origin = ''
        if '历史存档' in relative.parts or '历史草案' in relative.parts:
            category = 'archive'
        elif path.name in ('AGENTS.md', 'README.md') or title in ('知识库体检', '知识库可用性评估与改造验收') or source_type in ('entry', 'source-map', 'source-registry', 'review-index', 'conflict-index', 'work-register') or 'skills' in relative.parts or relative.parts[0] == 'Users' or source_type == 'conversation-evidence':
            category = 'system'
        elif '我的点子' in relative.parts:
            category, owner = 'system', 'self'
            children = personal_cards(path, project, body, meta)
            if not children:
                content = re.sub(r'<!--.*?-->|^#{1,6}\s+[^\n]*', '', body, flags=re.S | re.M).strip()
                if content:
                    category, origin = 'idea', personal_origin(path)
        elif '工作台收件箱' in relative.parts:
            # Empty instructions are not a user's idea; keep the source addressable.
            category, owner = 'system', 'self'
            pending = re.search(r'(?ms)^## 待整理\s*\n(.*?)(?=^## |\Z)', body)
            if pending:
                actual = re.sub(r'<!--.*?-->', '', pending.group(1), flags=re.S).strip()
                if actual:
                    children = [make_record(path, project, actual.splitlines()[0], actual, 'idea', anchor='pending', creator='创作者', owner='self', origin='随手记', meta=meta)]
        elif source_type == 'published-work' or '已发布作品' in relative.parts:
            category, owner = 'published', 'self'
        elif source_type == 'source-index':
            category = 'system'
            children = table_cards(path, project, body, vault, meta)
        elif source_type == 'external-samples':
            category = 'system'
            children = external_bullets(path, project, body, vault, meta)
        elif source_type == 'external-source':
            category, owner = 'peer', 'third_party'
        elif source_type in ('positioning-evidence', 'platform-evidence', 'decision-record', 'decision-log', 'data-review', 'monthly-review'):
            owner = 'self'
        creator = PROJECTS[project] if category == 'published' else None
        url = original_url(body) if category in ('peer', 'published', 'idea') else ''
        if category == 'peer':
            author = re.search(r'^- 作者[：:]\s*(.+)$', body, re.M)
            creator = author.group(1).strip() if author else '作者未标'
            child = make_record(path, project, title, body, 'peer', anchor=url or title, creator=creator, url=url, owner='third_party', text_kind='observation', section=str(relative.parent), meta=meta)
            children.append(enrich(child, body, vault))
            category = 'system'
        record = make_record(path, project, title, body, category, creator=creator, url=url, owner=owner, origin=origin, text_kind='observation' if category == 'peer' else 'note', section=str(relative.parent), meta=meta)
        # Preserve every pre-existing note key even if this file is now an external work.
        record['key'], record['id'], record['kind'] = f'{project}:note:{digest(path)}', digest(path), 'note'
        if category == 'published':
            platform_urls = [canonical(u) for _, u in links(body) if u.startswith(('https://', 'http://'))]
            record['platform_links'] = list(dict.fromkeys(platform_urls))
            first_date = re.search(r'\*\*抖音\*\*\s*(20\d{2}-\d{2}-\d{2}(?: \d{2}:\d{2}(?::\d{2})?)?)', body)
            if first_date:
                record['published_at'] = first_date.group(1)
            performance = re.search(r'(?m)^\|\s*抖音\s*\|([^\n]+)', body)
            if performance:
                cells = [c.strip().replace(',', '') for c in performance.group(1).strip().strip('|').split('|')]
                if len(cells) >= 5:
                    record['views'] = cells[0]
                    record['metrics'] = dict(zip(('likes', 'comments', 'favorites', 'shares'), cells[1:5]))
        records.append(record)
        records.extend(children)
        visible = int(record['default_visible']) + sum(c['default_visible'] for c in children)
        catalog.append({'path': str(path), 'relative_path': str(relative), 'status': 'read', 'category': category, 'cards': 1 + len(children), 'visible_cards': visible, 'previously_indexed': str(relative) in previous})
    counts = Counter(record['category'] for record in records)
    inventory = {'files': len(files), 'indexed_files': sum(c['status'] == 'read' for c in catalog), 'material_cards': sum(r['default_visible'] for r in records), 'hidden_files': sum(not c.get('visible_cards') for c in catalog), 'active_files': sum('历史存档' not in Path(c['relative_path']).parts and '历史草案' not in Path(c['relative_path']).parts for c in catalog), 'previous_indexed_files': len(previous), 'categories': dict(counts), 'catalog': catalog, 'linked_attachment_scope': '仅原笔记明确链接的 vault / AI号选题 下 TXT 和 JSON；未遍历全部附件与历史长对话'}
    return records, inventory, warnings
