type Point = {x: number; y: number};
const clamp = (value: number, limit: number) => Math.max(-limit, Math.min(value, limit));

export function initViewer(dialog: HTMLDialogElement) {
  const trigger = document.querySelector<HTMLAnchorElement>('[data-open]')!;
  const stage = dialog.querySelector<HTMLElement>('.viewer-stage')!;
  const img = stage.querySelector('img')!;
  const output = dialog.querySelector('output')!;
  const plus = dialog.querySelector<HTMLButtonElement>('[data-zoom-in]')!;
  const minus = dialog.querySelector<HTMLButtonElement>('[data-zoom-out]')!;
  const full = dialog.querySelector<HTMLButtonElement>('[data-full]')!;
  const close = dialog.querySelector<HTMLButtonElement>('[data-close]')!;
  const touches = new Map<number, Point>();
  let x = 0, y = 0, scale = 1;
  const max = 16;

  function paint() {
    x = clamp(x, Math.max(0, (img.clientWidth * scale - stage.clientWidth) / 2));
    y = clamp(y, Math.max(0, (img.clientHeight * scale - stage.clientHeight) / 2));
    img.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
    stage.style.cursor = scale > 1 ? 'grab' : 'zoom-in';
    output.value = Math.round(scale * 100) + '%';
    plus.disabled = scale === max;
    minus.disabled = scale === 1;
  }
  function fit() {
    if (!img.naturalWidth || !dialog.open) return;
    const ratio = Math.min(stage.clientWidth / img.naturalWidth, stage.clientHeight / img.naturalHeight);
    img.style.width = img.naturalWidth * ratio + 'px';
    img.style.height = img.naturalHeight * ratio + 'px';
    paint();
  }
  function zoom(factor: number, anchor?: Point) {
    const target = Math.max(1, Math.min(max, scale * factor));
    const box = stage.getBoundingClientRect();
    const cx = anchor ? anchor.x - box.left - box.width / 2 : 0;
    const cy = anchor ? anchor.y - box.top - box.height / 2 : 0;
    x = cx + (x - cx) * target / scale;
    y = cy + (y - cy) * target / scale;
    scale = target;
    paint();
  }
  img.onload = fit;
  new ResizeObserver(fit).observe(stage);
  trigger.onclick = event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    x = y = 0;
    scale = 1;
    if (!img.src) img.src = img.dataset.src!;
    dialog.showModal();
    plus.focus();
    fit();
    paint();
  };
  plus.onclick = () => zoom(1.5);
  minus.onclick = () => zoom(1 / 1.5);
  close.onclick = () => dialog.close();
  dialog.onclose = () => {
    touches.clear();
    if (document.fullscreenElement) void document.exitFullscreen();
    trigger.focus();
  };
  // Диалог уже покрывает окно. В разрешающих Fullscreen API браузерах
  // разворачиваем весь документ, поскольку dialog не может быть целью API.
  full.hidden = !document.fullscreenEnabled;
  full.onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      full.hidden = true;
    }
  };
  document.addEventListener('fullscreenchange', () => {
    full.title = document.fullscreenElement ? 'Выйти из полноэкранного режима' : 'Во весь экран';
    full.setAttribute('aria-label', full.title);
  });
  dialog.onkeydown = event => {
    switch (event.key) {
      case '+': case '=': zoom(1.5); break;
      case '-': zoom(1 / 1.5); break;
      case '0': zoom(1 / scale); break;
      case 'ArrowLeft': x += 60; break;
      case 'ArrowRight': x -= 60; break;
      case 'ArrowUp': y += 60; break;
      case 'ArrowDown': y -= 60; break;
      case 'Escape': dialog.close(); break;
      default: return;
    }
    event.preventDefault();
    paint();
  };
  stage.onwheel = event => {
    event.preventDefault();
    zoom(Math.exp(-event.deltaY * 0.002), event);
  };
  stage.ondblclick = event => zoom(scale > 1 ? 1 / scale : 2, event);

  function gesture() {
    const [a, b = a] = touches.values();
    return {
      x: (a.x + b.x) / 2, y: (a.y + b.y) / 2,
      distance: Math.hypot(a.x - b.x, a.y - b.y),
    };
  }
  stage.onpointerdown = event => {
    stage.setPointerCapture(event.pointerId);
    touches.set(event.pointerId, event);
  };
  stage.onpointermove = event => {
    if (!touches.has(event.pointerId)) return;
    const before = gesture();
    touches.set(event.pointerId, event);
    const after = gesture();
    x += after.x - before.x;
    y += after.y - before.y;
    if (before.distance) zoom(after.distance / before.distance, after);
    else paint();
  };
  stage.onlostpointercapture = event => touches.delete(event.pointerId);
}
