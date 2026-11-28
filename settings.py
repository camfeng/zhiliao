"""Public defaults plus optional, untracked local configuration."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def load_config(root=ROOT):
    root = Path(root).resolve()
    with (root / 'sources.json').open(encoding='utf-8') as f:
        config = json.load(f)
    local = root / 'sources.local.json'
    if local.is_file():
        with local.open(encoding='utf-8') as f:
            overrides = json.load(f)
        if not isinstance(overrides, dict):
            raise ValueError('sources.local.json 必须是 JSON 对象')
        config.update(overrides)
    for key in ('ai_archive', 'ai_vault', 'monitor_root', 'snapshot_root'):
        value = config.get(key)
        path = Path(value).expanduser() if value else root / '.disabled' / key
        config[key] = str((root / path).resolve() if not path.is_absolute() else path.resolve())
    skill = config.get('monitor_skill')
    if skill:
        path = Path(skill).expanduser()
        config['monitor_skill'] = str((root / path).resolve() if not path.is_absolute() else path.resolve())
    config.setdefault('monitor_skill', '')
    return config

CONFIG = load_config()
PROJECTS = {key: str(CONFIG.get('accounts', {}).get(key, {}).get('name') or default)
            for key, default in {'ai': '我的主账号', 'parenting': '我的第二账号'}.items()}
ACCOUNT_RULES = {key: '当前账号：' + name + '。' + str(CONFIG.get('accounts', {}).get(key, {}).get('description') or '根据本账号真实材料创作，缺少本人事实时明确标注，不编造个人经历。')
                 for key, name in PROJECTS.items()}
