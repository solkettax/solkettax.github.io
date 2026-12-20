import { items } from './data';
import regionPublications from './region-publications.json';

export const archiveOnly = 'pervyy-shag-k-sluzhbe';
export const selected = [
  { slug: 'ya-mogu-bol-she-ya-khochu-bol-she', lead: 'Герой зарисовки учится помогать тем, кто вернулся с военной службы.' },
  { slug: 'ty-tam-gde-dolzhen-byt' },
  { slug: 'nadyozhnyy-finansovyy-fundament-armii' },
  { slug: 'v-krasnoyarske-spasli-golodnogo-malysha-kotoryy-nakhodilsya-odin-v-gryaznoy-kvartire' },
  { slug: 'strana-voskhodyashchego-solntsa-mozhet-zatmit-vashington' },
].flatMap(({slug, lead}) => {
  const work = items.find(item => item.slug === slug);
  return work ? [{work, lead: lead ?? work.description ?? work.subtitle}] : [];
});
export const publishers = [...new Set(items.map(work => work.publisher))];
export const printPages = new Set(items.flatMap(({publisher, publicationDate, issueNumber, pageNumber}) =>
  issueNumber ? (pageNumber ?? []).map(page => JSON.stringify([publisher, publicationDate, issueNumber.replace(/^№\s*/, ''), page])) : [],
)).size;
export const publisherPath = (publisher: string) => '/archive/?' + new URLSearchParams({publisher});

export const regionCount = regionPublications.filter(region => items.some(work => region.ids.includes(work.id))).length;
