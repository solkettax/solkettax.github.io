import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import sharp from 'sharp';

export interface Work {
  id: string;
  slug: string;
  title: string;
  author: string;
  authorRole: string;
  publicationDate: string;
  publisher: string;
  issueNumber?: string;
  pageNumber?: number[];
  genre: string;
  subtitle?: string;
  description?: string;
  content?: string;
  coauthors?: string[];
  category?: string;
  regions?: string[];
  tags?: string[];
  images?: {src: string; caption?: string; alt: string}[];
  imageCredits?: string[];
  publicSourceUrl?: string;
  newspaperCrop?: string;
  featured?: boolean;
  wordCount?: number;
  characterCount?: number;
  readingTime?: number;
  updatedAt?: string;
}
const dir = process.env.PRESS_CONTENT || 'content';
export const items: Work[] = JSON.parse(readFileSync(join(dir,'publications.json'),'utf8'));
items.sort((a,b) => b.publicationDate.localeCompare(a.publicationDate) || a.slug.localeCompare(b.slug));

export const preloadFonts = ['literata-cyrillic','manrope-cyrillic','manrope-latin'].map(name=>'/fonts/'+name+'-wght-normal.woff2');
const meta = new Map<string,{width:number;height:number;srcset?:string}>();
for (const work of items) {
  for (const src of [work.newspaperCrop,...(work.images ?? []).map(image=>image.src)]) {
    if (!src || meta.has(src)) continue;
    const {width,height} = await sharp(join(dir,src)).metadata();
    const sources = [480,960].filter(w=>w<width).map(w=>src.replace(/\.webp$/, '-'+w+'.webp')+' '+w+'w');
    meta.set(src,{width,height,srcset: [...sources,src+' '+width+'w'].join(', ')});
  }
}
export function imageProps(src:string) {
  const size=meta.get(src);
  if (!size) throw new Error('В каталоге нет изображения');
  return size;
}
