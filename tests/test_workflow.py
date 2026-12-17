"""Полный цикл на вымышленных документах, без изменения папки content."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from samples import make_issue


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setenv('PRESS_HOME', str(tmp_path/'home'))

    def run(*args, fail=False):
        result = subprocess.run(
            [sys.executable, '-m', 'importer', *map(str, args)],
            capture_output=True, encoding='utf-8', timeout=60,
            env={**os.environ, 'PYTHONUTF8': '1'},
        )
        assert result.returncode == int(fail), result.stdout + result.stderr
        if '--json' in args:
            return json.loads(result.stdout)
        return result.stdout
    return run


def current(cli):
    item, = cli('list', '--json')
    return item


def override(cli, tmp_path, **fields):
    patch = tmp_path/'patch.json'
    patch.write_text(json.dumps(fields), encoding='utf-8')
    cli('edit', current(cli)['id'], patch)
    return current(cli)


def export(cli, tmp_path):
    directory = tmp_path/'result'
    cli('export', '--output', directory)
    return json.loads((directory/'publications.json').read_text('utf-8'))


def approve(cli, item, parts='card'):
    cli('approve', item['id'], '--revision', item['revision'], '--parts', parts)


def test_deduplication(cli, tmp_path):
    folder = tmp_path/'incoming'
    folder.mkdir()
    path = make_issue(folder/'sample.pdf')
    cli('scan', path)
    first = current(cli)
    cli('scan', path)
    moved = path.rename(folder/'renamed.pdf')
    cli('scan', moved)
    assert Path(cli('sources', '--json')[0]['sourcePath']).exists()
    nested = folder/'sub'
    nested.mkdir()
    copy = shutil.copy(moved, nested)
    cli('scan', copy)
    cli('scan-folder', folder)
    item = current(cli)
    assert (item['id'], item['revision']) == (first['id'], first['revision'])


def test_revision(cli, tmp_path):
    path = make_issue(tmp_path/'sample.pdf')
    cli('scan', path)
    initial = current(cli)
    boxes = [[0, 17, 74, 287, 448]]
    edited = override(cli, tmp_path, title='Старый мост', boundingBoxes=boxes)
    assert edited['slug'] == initial['slug']
    cli('approve', initial['id'], '--revision', initial['revision'], fail=True)
    cli('scan', path)
    assert current(cli)['revision'] == edited['revision']
    approve(cli, edited)
    published, = export(cli, tmp_path)
    assert published['title'] == 'Старый мост'
    make_issue(path, title='Дорога к реке')
    cli('scan', path)
    pending = current(cli)
    assert pending['id'] == edited['id'] and pending['slug'] == edited['slug']
    assert pending['title'] == edited['title'] and pending['boundingBoxes'] == boxes
    assert pending['reviewStatus'] == 'needs_review'
    assert pending['sourceRevision'] > initial['sourceRevision']
    assert export(cli, tmp_path) == [published]
    path.unlink()
    cli('scan', path, fail=True)
    assert cli('sources', '--json')[0]['sourceStatus'] == 'source_missing'
    assert export(cli, tmp_path) == [published]


def test_scope(cli, tmp_path):
    path = make_issue(tmp_path/'sample.pdf', neighbor='Сергей Савенко')
    cli('scan', path)
    first, second = sorted(cli('list', '--json'), key=lambda item: item['title'])
    assert first['id'] != second['id'] and first['photoBoxes']
    assert not export(cli, tmp_path)
    cli('reject', second['id'])
    approve(cli, first)
    item, = export(cli, tmp_path)
    assert item['title'] == first['title']
    assert not {'content', 'images', 'imageCredits', 'newspaperCrop', 'sourceFileId',
                'sourcePath', 'sourceHash', 'boundingBoxes', 'detectedSignature',
                'approvalHistory', 'manualOverrides', 'reviewStatus'} & item.keys()
    assert 'PRIVATE_CANARY' not in str(item)
    assert [p.name for p in (tmp_path/'result').rglob('*') if p.is_file()] == ['publications.json']


def test_media(cli, tmp_path):
    cli('scan', make_issue(tmp_path/'sample.pdf'))
    work = override(cli, tmp_path, photoAlts=['Летний сад'], photoCaptions=['Вид на сад'])
    approve(cli, work, 'card,text,images,crop')
    item, = export(cli, tmp_path)
    assert 'На рассвете' in item['content'] and 'PRIVATE_CANARY' not in str(item)
    photo, = item['images']
    for src in (photo['src'], item['newspaperCrop']):
        assert src.startswith('/media/') and src.endswith('.webp')
        with Image.open(tmp_path/'result'/src.lstrip('/')) as image:
            assert image.format == 'WEBP'
            assert 'exif' not in image.info and 'xmp' not in image.info
            colors = list(image.convert('RGB').resize((120, 120)).get_flattened_data())
            assert not any(r > 180 and g < 80 and b < 80 for r, g, b in colors)
            assert any(r < 80 and g > 180 and b < 80 for r, g, b in colors)


def test_unreadable_sources(cli, tmp_path):
    scan = make_issue(tmp_path/'scan.pdf', scan=True)
    cli('scan', scan)
    assert cli('sources', '--json')[0]['sourceStatus'] == 'needs_ocr'
    broken = tmp_path/'broken.pdf'
    broken.write_bytes(b'%PDF')
    cli('scan', broken, fail=True)
    assert any(s['sourceStatus'] == 'error' for s in cli('sources', '--json'))
    assert not cli('list', '--json')


def test_read_retry(cli, tmp_path, monkeypatch):
    from importer.__main__ import main
    path = make_issue(tmp_path/'sample.pdf')
    read = Path.read_bytes

    def inaccessible(self):
        if self == path:
            raise PermissionError('Временно занят')
        return read(self)

    with monkeypatch.context() as m:
        m.setattr(Path, 'read_bytes', inaccessible)
        assert main(['scan', str(path)]) == 1
    cli('scan', path)
    assert current(cli)['reviewStatus'] in ('detected', 'needs_review')


def test_recovery(cli, tmp_path, monkeypatch):
    from importer.__main__ import main
    output = tmp_path/'result'
    cli('scan', make_issue(tmp_path/'sample.pdf'))
    assert not export(cli, tmp_path)
    approve(cli, current(cli))
    replace = os.replace

    def interrupt(src, dst, *args, **kwargs):
        if Path(src).name.endswith('.stage') and Path(dst) == output:
            raise KeyboardInterrupt
        return replace(src, dst, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, 'replace', interrupt)
        with pytest.raises(KeyboardInterrupt):
            main(['export', '--output', str(output)])
    assert len(export(cli, tmp_path)) == 1
    assert not (tmp_path/'.result.stage').exists()


def test_concurrent_scan(cli, tmp_path):
    path = make_issue(tmp_path/'sample.pdf')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda p: cli('scan', p), (path, path)))
    assert current(cli)['sourceRevision'] == 1


def test_crop_without_photo(cli, tmp_path):
    """Даже при ручной рамке на весь материал фото требует своего допуска."""
    cli('scan', make_issue(tmp_path/'sample.pdf'))
    work = override(cli, tmp_path, boundingBoxes=[[0, 15, 70, 289, 445]])
    approve(cli, work, 'card,crop')
    item, = export(cli, tmp_path)
    assert 'images' not in item
    with Image.open(tmp_path/'result'/item['newspaperCrop'].lstrip('/')) as img:
        for lo, hi in img.convert('RGB').getextrema():
            assert lo < 100 and hi > 200
        assert min(img.getpixel((img.width//2, img.height//3))) > 240


def test_five_works(cli, tmp_path):
    cases = [
        ('Сергей САВЕНКО', 'author', 'Мост через реку'),
        ('С. Савенко', 'author', 'Дорога к реке'),
        ('Материал подготовил Сергей Савенко', 'author', 'Утренняя прогулка'),
        ('Полосу подготовили Пётр ПРИМЕР и Сергей САВЕНКО', 'page_coeditor', 'Школьное лето'),
        ('Полосу подготовил Сергей САВЕНКО', 'page_editor', 'Новый сезон'),
    ]
    folder = tmp_path/'issues'
    folder.mkdir()
    for i, (sign, _, title) in enumerate(cases, 1):
        make_issue(folder/f'{i}.pdf', sign, title, number=i)
    cli('scan-folder', folder)
    works = cli('list', '--json')
    assert len(works) == 5
    for work in works:
        _, role, title = cases[int(work['issueNumber']) - 1]
        assert work['authorRole'] == role
        if role == 'author':
            assert title == work['title']
        approve(cli, work)
    assert len(export(cli, tmp_path)) == 5


def test_web_card_in_catalogue(tmp_path, monkeypatch):
    from importer import storage as storage
    from importer.web import register
    from importer.export import export as export_catalogue

    monkeypatch.setenv("PRESS_HOME", str(tmp_path / "private"))
    home = storage.private_home()
    state = storage.read(home)
    source = tmp_path / "saved.html"
    source.write_text("<html><script>PRIVATE_CANARY</script></html>", encoding="utf-8")
    fields = dict(title="Старый мост", author="Редактор", authorRole="author",
                  publicationDate="2030-07-14", publisher="Газета", genre="Заметка",
                  publicSourceUrl="https://example.org/archive/bridge")
    record = register(home, state, source, fields)
    assert register(home, state, source, fields)["id"] == record["id"]
    assert record["reviewStatus"] == "needs_review"
    with pytest.raises(ValueError):
        storage.decide(state, record, record["revision"], ["card", "text"])
    storage.decide(state, record, record["revision"], ["card"])
    output = tmp_path / "export"
    assert export_catalogue(home, state, output) == 1
    result, = json.loads((output / "publications.json").read_text())
    assert result["publicSourceUrl"] == fields["publicSourceUrl"]
    assert {"issueNumber", "pageNumber", "sourceKind"}.isdisjoint(result)
    assert not list((output / "media").iterdir())
