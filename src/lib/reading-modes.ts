export function initReadingModes(nav: HTMLElement) {
  const tabs = Array.from(nav.querySelectorAll<HTMLAnchorElement>('a'));
  const panels = tabs.map(tab => document.getElementById(tab.hash.slice(1)));
  if (tabs.length < 2 || panels.some(panel => !panel)) return;

  nav.setAttribute('role', 'tablist');
  tabs.forEach((tab, index) => {
    const panel = panels[index]!;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', panel.id);
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('aria-labelledby', tab.id);
    panel.tabIndex = 0;
  });

  function select(index: number) {
    tabs.forEach((tab, position) => {
      const active = position === index;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      panels[position]!.hidden = !active;
    });
  }

  const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined;
  const entry = history.state?.readingMode;
  const saved = navigation?.type === 'back_forward' && entry?.url === location.href ? entry.hash : undefined;
  select(Math.max(0, tabs.findIndex(tab => tab.hash === (saved ?? location.hash))));

  function choose(index: number) {
    select(index);
    try {
      history.replaceState({ ...history.state, readingMode: {url: location.href, hash: tabs[index].hash} }, '');
    } catch {}
  }
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      choose(index);
    });
    tab.addEventListener('keydown', event => {
      let next = index;
      switch (event.key) {
        case 'ArrowRight': next = (index + 1) % tabs.length; break;
        case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break;
        case 'Home': next = 0; break;
        case 'End': next = tabs.length - 1; break;
        case ' ': break;
        default: return;
      }
      event.preventDefault();
      choose(next);
      tabs[next].focus();
    });
  });
}
