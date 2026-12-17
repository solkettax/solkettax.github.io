import type { Work } from './data';

export const pathFor = (work: Work) =>
  `/publications/${work.publicationDate.slice(0, 4)}/${work.slug}/`;

export function dateLabel(iso: string) {
  return new Date(iso).toLocaleDateString('ru-RU', {
    day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC',
  }).replace(/\s*г\.$/, '');
}

export const roles: Record<string, string> = {
  author: 'Автор',
  coauthor: 'Соавтор',
  page_editor: 'Подготовка полосы',
  page_coeditor: 'Совместная подготовка полосы',
  photographer: 'Фотограф',
};

export function excerpt(work: Work) {
  const text = work.description || work.subtitle || work.content?.split('\n')[0] || '';
  if (text.length <= 165) return text;
  return text.slice(0, 163).replace(/\s+\S*$/, '').trimEnd() + '…';
}

export function issueLabel(work: Work) {
  if (!work.issueNumber || !work.pageNumber?.length) return '';
  const issue = work.issueNumber.replace(/^№\s*/, '');
  const label = work.pageNumber.length === 1 ? 'полоса' : 'полосы';
  return `№ ${issue}, ${label} ${work.pageNumber.join(', ')}`;
}
