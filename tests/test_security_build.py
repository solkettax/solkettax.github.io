"""Проверка границы между решениями редактора и публичной сборкой на макете."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from samples import make_issue


def test_card_only_build(tmp_path):
    root = Path(__file__).resolve().parents[1]
    website = tmp_path / 'site'
    website.mkdir()
    if not shutil.which('node') or not (root / 'node_modules/astro').exists():
        pytest.skip('Сначала установите Node.js 24 и выполните npm ci')
    try:
        (website / 'node_modules').symlink_to(root / 'node_modules', target_is_directory=True)
    except OSError:
        pytest.skip('Для изолированной копии нужны права на создание ссылки на node_modules')
    for folder in ('src', 'scripts', 'public'):
        shutil.copytree(root / folder, website / folder)
    for name in ('package.json', 'astro.config.mjs', 'tsconfig.json'):
        shutil.copy(root / name, website)
    env = {**os.environ, 'PRESS_HOME': str(tmp_path / 'private'), 'PYTHONUTF8': '1',
           'ASTRO_TELEMETRY_DISABLED': '1'}
    env.pop('CI', None)

    def cli(*args):
        return subprocess.check_output(
            [sys.executable, '-m', 'importer', *args], env=env, cwd=root, timeout=60, encoding='utf8')

    def build():
        return subprocess.run(['node', 'scripts/build.mjs'], cwd=website, env=env,
                              capture_output=True, timeout=90)

    doc = make_issue(tmp_path / 'source.pdf', neighbor='Сергей САВЕНКО')
    cli('scan', str(doc))
    card, other = sorted(json.loads(cli('list', '--json')), key=lambda row: row['title'])
    assert card['photoBoxes'] and 'PRIVATE_CANARY' in other['content']
    cli('reject', other['id'])
    cli('approve', card['id'], '--revision', str(card['revision']), '--parts', 'card')
    cli('export', '--output', str(website / 'content'))
    result = build()
    assert result.returncode == 0, result.stderr
    dist = website / 'dist'
    assert card['title'] in (dist / 'archive/index.html').read_text('utf8')
    forbidden = ['PRIVATE_CANARY', other['title'], other['id'], other['slug'], 'На рассвете',
                 'sourcePath', 'reviewStatus', 'sourceFileId', 'boundingBoxes', card['sourceHash']]
    for path in dist.rglob('*'):
        if path.is_file():
            assert path.suffix not in ('.webp', '.pdf', '.map', '.json')
            data = path.read_bytes()
            assert not any(word.encode() in data for word in forbidden)

    def fingerprints():
        return {p.relative_to(dist): hashlib.sha256(p.read_bytes()).digest()
                for p in dist.rglob('*') if p.is_file()}

    # Посторонний файл, скопированный Astro, не должен попадать в рабочую версию.
    first = fingerprints()
    (website / 'public/private.pdf').write_bytes(b'%PDF-control')
    failed = build()
    assert failed.returncode != 0 and 'Лишний'.encode() in failed.stderr
    assert fingerprints() == first
    assert not list(website.glob('.dist-*')) and not (website / 'dist.lock').exists()
