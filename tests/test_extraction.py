"""Приёмочные испытания на полностью синтетических полосах."""
import fitz
import pytest

from importer.extraction import extract
from importer.layout import reflow
from samples import make_issue


@pytest.mark.parametrize('signature,role', [
    ('Сергей САВЕНКО', 'author'),
    ('С. Савенко', 'author'),
    ('Курсант Сергей САВЕНКО', 'author'),
    ('Курсант 4-го курса Сергей САВЕНКО', 'author'),
    ('Сергей Савенко,\nкурсант 4 курса ВУМО,\nКировская область', 'author'),
    ('СЕРГЕЙ   САВЕНКО', 'author'),
    ('Сергей\nСавенко', 'author'),
    ('Материал подготовил Сергей Савенко', 'author'),
    ('Полосу подготовил Сергей САВЕНКО', 'page_editor'),
    ('Полосу подготовили Пётр ПРИМЕР и Сергей САВЕНКО', 'page_coeditor'),
    ('Пётр ПРИМЕР и Сергей Савенко', 'coauthor'),
    ('Фото Сергея Савенко', 'photographer'),
])
def test_role(tmp_path, signature, role):
    result = extract(make_issue(tmp_path/'sample.pdf', signature))
    assert result['issueNumber'] == '41'
    assert result['publicationDate'] == '2030-03-09'
    assert result['hasText'] and result['pageCount'] == 1
    entry, = result['candidates']
    assert entry['authorRole'] == role
    assert entry['pageNumber'] == [1]
    assert 'савенко' in entry['detectedSignature'].lower()
    assert entry['reasons'] and 0 <= entry['confidence'] <= 1
    assert entry['context'] and entry['extractionMethod']
    if role in ('author', 'coauthor'):
        assert entry['title'] == 'Мост через реку'


@pytest.mark.parametrize('signature', [
    '', 'Пётр Савенко', 'Иван Пример',
    'Встречу провёл Сергей Савенко в среду.',
    'Сергей Савенко, курсант 4 курса ВУМО, рассказал о встрече.',
])
def test_negative(tmp_path, signature):
    result = extract(make_issue(tmp_path/'sample.pdf', signature))
    assert all(c['authorRole'] in ('mention', 'unknown') for c in result['candidates'])


def test_separate_authors(tmp_path):
    path = make_issue(tmp_path/'sample.pdf', neighbor='Сергей Савенко')
    works = extract(path)['candidates']
    assert {w['title'] for w in works} == {'Мост через реку', 'Соседняя заметка'}
    assert len(works) == 2


@pytest.mark.parametrize('photo', [True, False])
def test_regions(tmp_path, photo):
    path = make_issue(tmp_path/'sample.pdf', photo=photo)
    entry, = extract(path)['candidates']
    for index, x0, y0, x1, y1 in entry['boundingBoxes'] + entry['photoBoxes']:
        assert index == 0 and 0 <= x0 < x1 <= 300 and 38 <= y0 < y1 <= 800
    assert len(entry['photoBoxes']) == int(photo)
    if photo:
        _, *box = entry['photoBoxes'][0]
        area = fitz.Rect(20, 110, 270, 260)
        assert (fitz.Rect(box) & area).get_area() > .99 * area.get_area()
    text = reflow(path, entry['boundingBoxes'])
    assert 'PRIVATE_CANARY' not in text and 'ПРИМЕР' not in text
    assert 'На рассвете' in text and 'апреле' in text and 'Кто-то' in text


def test_continuation(tmp_path):
    path = make_issue(tmp_path/'sample.pdf', continuation=True)
    entry, = extract(path)['candidates']
    assert entry['pageNumber'] == [1, 2]
    text = reflow(path, entry['boundingBoxes'])
    assert text.index('На рассвете') < text.index('Вечером')
    assert 'PRIVATE_CANARY' not in text


def test_unreadable(tmp_path):
    path = tmp_path/'sample.pdf'
    path.write_bytes(b'%PDF-1.6\n%%EOF')
    with pytest.raises(ValueError):
        extract(path)
    scan = extract(make_issue(path, scan=True))
    assert not scan['hasText'] and not scan['candidates']
    assert 'OCR' in str(scan['warnings'])


def test_missing_header(tmp_path):
    result = extract(make_issue(tmp_path/'sample.pdf', header=False))
    assert not result['publicationDate'] and not result['issueNumber']
    assert result['warnings']


def test_filename_mismatch(tmp_path):
    result = extract(make_issue(tmp_path/'30.04.pdf'))
    assert result['publicationDate'] == '2030-03-09' and result['warnings']


def test_fuzzy(tmp_path):
    result = extract(make_issue(tmp_path/'sample.pdf', signature='Сергей Савенк0'))
    entry, = result['candidates']
    assert entry['authorRole'] == 'unknown'
    assert entry['confidence'] <= .5
