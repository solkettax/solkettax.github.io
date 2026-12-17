"""A static, private contact sheet. No listener, remote scripts or web requests."""
from base64 import b64encode
from difflib import unified_diff
from html import escape
from io import BytesIO
import json

import pymupdf as pdf
from PIL import Image

from ..export import EDITABLE, crop, render_crop, snapshot
from ..storage import atomic

HEAD = """<!doctype html>
<html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<title>Закрытая сверка · PRESS</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1600px;padding:2vw 4vw;background:#f5f3ee;color:#191919;font:16px/1.5 system-ui;overflow-wrap:anywhere}
h1,h2,.text{font-family:Georgia,serif}h1{font-size:clamp(28px,4vw,62px);line-height:1.04;margin:1em 0 .4em}
a,summary,b,output{color:#8b1e2d}summary{cursor:pointer;font-weight:600}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}
summary,details,figure,li{margin:1em 0}main{display:grid;grid-template-columns:55% 41%;gap:4%}section{min-width:0}
article{border-top:2px solid;margin:2.5rem 0}img,svg{width:100%;display:block}svg{cursor:crosshair;touch-action:none}
input:not(:checked)~svg g{display:none}figcaption{margin-bottom:1em}output{display:block;font:15px monospace;position:sticky;top:0;padding:12px;background:white}
.text{white-space:pre-wrap;font-size:19px;max-width:66ch}details{border-top:1px solid #bbb;padding:.4em 0}
@media(max-width:850px){main{display:block}svg{touch-action:pan-y}}
</style>
<body><header><b>PRESS</b> / Закрытая сверка · Не распространять</header>
"""
SCRIPT = """
<script>
for(const page of document.querySelectorAll('svg')){
 const result=page.parentNode.querySelector('output')
 let start
 const point=e=>{
   const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(page.getScreenCTM().inverse())
   return [p.x,p.y].map((v,i)=>Math.round(Math.max(0,Math.min(v,page.viewBox.baseVal[i?'height':'width']))*10)/10)
 }
 page.onpointerdown=e=>{start=point(e);page.setPointerCapture(e.pointerId)}
 page.onpointermove=e=>{
   const [x,y]=point(e)
   if(start){
     const [a,b]=start
     result.textContent=JSON.stringify([+page.dataset.index,Math.min(a,x),Math.min(b,y),Math.max(a,x),Math.max(b,y)])
   }
 }
 page.onpointerup=page.onpointercancel=()=>{start=null}
}
</script></body></html>"""


def code(data):
    return '<pre>' + escape(json.dumps(data, ensure_ascii=False, indent=2)) + '</pre>'


def uri(image):
    buf = BytesIO()
    image.save(buf, "WEBP", quality=91)
    return "data:image/webp;base64," + b64encode(buf.getvalue()).decode()


def image_tag(image, name):
    return f'<figure><figcaption>{escape(name)}</figcaption><img loading="lazy" src="{uri(image)}" alt="{escape(name)}"></figure>'


def original(page, row):
    width, height = page.rect.width, page.rect.height
    scale = min(3, 3000 / height, 2400 / width)
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), annots=False)
    data = uri(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    marks = []
    for field, color in (("boundingBoxes", "#9d0f29"), ("photoBoxes", "#006375")):
        for i, (n, x, y, x1, y1) in enumerate(row.get(field, []), 1):
            if n == page.number:
                marks.append(f'<g fill="{color}"><rect x="{x}" y="{y}" width="{x1-x}" height="{y1-y}" fill-opacity=".08" stroke="{color}" stroke-width="1"/><text x="{x}" y="{y+9}" font-size="9" stroke="white" paint-order="stroke">{i}</text></g>')
    return f"""<figure><figcaption>Индекс PDF {page.number} · {width:.1f} × {height:.1f} пт</figcaption>
        <input id="p{page.number}" type="checkbox" checked>
        <label for="p{page.number}">Порядок текста и фото</label>
        <output>Потяните мышью по полосе для координат</output>
        <svg data-index="{page.number}" viewBox="0 0 {width} {height}">
        <image width="{width}" height="{height}" href="{data}"/>{''.join(marks)}</svg></figure>"""


def changes(chain):
    if len(chain) < 2:
        return ""
    def lines(row):
        return json.dumps(row, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    diff = unified_diff(lines(chain[-2]), lines(chain[-1]), "Предыдущая", "Текущая", lineterm="")
    return '<details><summary>Изменения с прошлой ревизии</summary><pre>' + escape("\n".join(diff)) + '</pre></details>'


def sheet(home, chain, source):
    row = chain[-1]
    key = row["id"]
    title = escape(row.get("title", "Не найдено"))
    meta = " · ".join(escape(str(row.get(k, ""))) for k in (
        "publicationDate", "publisher", "issueNumber", "pageNumber", "genre", "authorRole"))
    visuals = []
    original_pages = []
    try:
        if row.get("sourceKind") == "web":
            visuals.append("<p>Карточка онлайн-публикации. Сверьте автора, дату и ссылку на оригинал.</p>")
            path = None
        else:
            path = snapshot(home, row)
        if path:
            with pdf.open(path) as doc:
                indices = sorted({b[0] for k in ("boundingBoxes", "photoBoxes") for b in row.get(k, [])})
                for index in indices:
                    if index in range(len(doc)):
                        original_pages.append(original(doc[index], row))
            if row.get("boundingBoxes"):
                visuals.append(image_tag(render_crop(path, row, False), "Вырезка без фотографий"))
                if row.get("photoBoxes"):
                    visuals.append(image_tag(render_crop(path, row, True), "Вырезка с выбранными фотографиями"))
            for i, box in enumerate(row.get("photoBoxes", []), 1):
                visuals.append(image_tag(crop(path, [box]), f"Фотография {i} · {box}"))
    except (ValueError, OSError, RuntimeError) as err:
        visuals.append('<b>' + escape(str(err)) + '</b>')
    return HEAD + f"""
        <a href="index.html">Все кандидаты</a>
        <h1>{title}</h1>
        <p>{meta}</p><p><b>{escape(row["reviewStatus"])} · Ревизия {row["revision"]}</b> · {escape(source["sourceStatus"])}</p>
        <p>{escape(" ".join(source["warnings"] + source["processingErrors"] + row["processingErrors"]))}</p>
        <p>Подпись в PDF — <b>{escape(row.get("detectedSignature", ""))}</b>.
        Уверенность {row.get("confidence", 0):.0%}. {escape(" ".join(row.get("reasons", [])))}</p>
        <blockquote>{escape(row.get("context", ""))}</blockquote>
        <code>python -m importer edit {key} patch.json</code>
        <details><summary>Поля для правки · скопируйте только изменяемые ключи</summary>
        {code({k: row[k] for k in sorted(EDITABLE) if k in row})}</details>
        {changes(chain)}
        <details><summary>Исходные значения, правки и решения</summary>{code(row)}</details>
        <main><section><h2>Оригинал</h2>Текст отмечен бордовым, снимки — синим.
        {''.join(original_pages)}</section>
        <section><h2>Текст</h2><p class="text">{escape(row.get("content", ""))}</p>
        <h2>Разрешаемые области</h2>{''.join(visuals)}</section></main>
        """ + SCRIPT


def review(home, state, selected):
    directory = home / "review"
    directory.mkdir(mode=0o700, exist_ok=True)
    links = []
    chosen = "index.html"
    for key, chain in state["works"].items():
        row = chain[-1]
        source = state["sources"][row["sourceFileId"]]
        name = f'{key}-{row["revision"]}.html'
        if selected and selected != key:
            continue
        chosen = name
        atomic(directory / name, sheet(home, chain, source).encode())
        links.append(f'<li><a href="{name}">{escape(row.get("title", "Не найдено"))}</a> · {escape(row["reviewStatus"])} · {escape(row.get("authorRole", ""))}</li>')
    body = HEAD + '<h1>Проверка материалов</h1><ol>' + ''.join(links) + '</ol>'
    body += '<details><summary>Источники и очередь ручного разбора</summary>'
    body += code(list(state["sources"].values()) + list(state["errors"].values())) + '</details>' + SCRIPT
    atomic(directory / "index.html", body.encode())
    return directory / (chosen if selected else "index.html")
