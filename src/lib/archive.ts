const normalize = (text: string) => text.toLowerCase().replaceAll('ё', 'е')
  .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

export function archive(form: HTMLFormElement) {
  const viewButtons = document.querySelectorAll<HTMLButtonElement>('[data-view]');
  const container = document.querySelector<HTMLElement>('.results')!;
  const empty = document.querySelector<HTMLElement>('.empty')!;
  const search = form.querySelector<HTMLInputElement>('#search')!;
  const cards = Array.from(container.querySelectorAll<HTMLElement>('.card'), node => {
    const text = normalize(node.dataset.text!);
    node.removeAttribute('data-text');
    return {node, text, data: node.dataset};
  });
  const fields = form.querySelectorAll<HTMLInputElement | HTMLSelectElement>('input,select');
  const query = new URLSearchParams(location.search);
  let list = query.get('view') === 'list';
  let lastSort = '';
  for (const field of fields) field.value = query.get(field.name) || '';
  const collator = new Intl.Collator('ru', {ignorePunctuation: true});
  function render() {
    const params = new URLSearchParams();
    for (const field of fields) if (field.value) params.set(field.name, field.value);
    const sort = params.get('sort') || '';
    if (sort !== lastSort) {
      cards.sort(({data:a}, {data:b}) => {
        if (sort === 'title') return collator.compare(a.title!, b.title!);
        if (sort === 'length') return Number(b.length || 0) - Number(a.length || 0);
        return (sort === 'old' ? 1 : -1) * a.date!.localeCompare(b.date!);
      });
      container.replaceChildren(...cards.map(card => card.node));
      lastSort = sort;
    }
    const terms = normalize(search.value).split(' ');
    const filters = [...params.entries()].filter(([name]) => name !== 'sort' && name !== 'q');
    let count = 0;
    for (const {node, data, text} of cards) {
      node.hidden = !terms.every(term => text.includes(term))
        || !filters.every(([name, value]) => data[name] === value);
      if (!node.hidden) count++;
    }
    form.querySelector('output')!.value = 'Найдено ' + count + ' из ' + cards.length;
    empty.hidden = count > 0;
    container.classList.toggle('list', list);
    if (list) params.set('view', 'list');
    viewButtons.forEach(button => button.setAttribute('aria-pressed', String((button.dataset.view === 'list') === list)));
    const url = new URL(location.href);
    url.search = params.toString();
    if (url.href !== location.href) history.replaceState(null, '', url.href);
  }
  viewButtons.forEach(button => button.onclick = () => {
    list = button.dataset.view === 'list';
    render();
  });
  form.oninput = render;
  form.onsubmit = event => {
    event.preventDefault();
    render();
  };
  form.onreset = event => {
    event.preventDefault();
    for (const field of fields) field.value = '';
    render();
    search.focus();
  };
  empty.querySelector('button')!.onclick = () => form.reset();
  render();

  // Сохраняем фокус при переходе из выдачи и явном возврате из материала.
  container.addEventListener('click', event => {
    const link = (event.target as Element).closest('a');
    if (!link) return;
    history.replaceState({last: link.pathname}, '', location.href);
    try {
      sessionStorage.setItem('archive-link', JSON.stringify([link.pathname, location.search]));
    } catch {}
  });
  window.addEventListener('pageshow', () => {
    let last;
    try {
      last = sessionStorage.getItem('archive-focus');
      sessionStorage.removeItem('archive-focus');
    } catch {}
    const from = document.referrer && new URL(document.referrer);
    const target = history.state?.last || last ||
      (from && from.origin === location.origin && from.pathname.startsWith('/publications/') && from.pathname);
    if (!target) return;
    const link = Array.from(container.querySelectorAll<HTMLAnchorElement>('.card:not([hidden]) h2 a'))
      .find(anchor => anchor.pathname === target);
    link?.focus();
  });
}
