import {mkdtempSync, renameSync, writeFileSync, mkdirSync, copyFileSync, rmSync, existsSync, realpathSync} from 'node:fs';
import {join, resolve, dirname, basename, sep} from 'node:path';
import {spawnSync} from 'node:child_process';
import {homedir} from 'node:os';
import {cpSync} from 'node:fs';
import sharp from 'sharp';
import {validateContent, checkPublic} from './check-public.mjs';
import {derive} from './derive.mjs';
import {newspaperPdf} from './newspaper-pdf.mjs';

const local = process.argv.includes('--local');
const home = resolve(process.env.PRESS_HOME || join(homedir(),'.savenko-press'));
const source = local ? join(home,'preview') : resolve('content');
const out = local ? join(home,'local-dist') : resolve('dist');
if(local && (realpathSync(home)+sep).startsWith(realpathSync('.')+sep))
  throw Error('Закрытая сборка должна быть вне репозитория');
const previous = out+'.previous';
const lock = out+'.lock';
mkdirSync(lock, {mode:0o700});
const content = join(lock,"content");
let stage;
const origin='https://solkettax.github.io';
try {
  if(!existsSync(out) && existsSync(previous)) renameSync(previous,out);
  validateContent(source);
  cpSync(source, content, {recursive:true});
  const items = validateContent(content);
  stage = mkdtempSync(join(dirname(out),'.'+basename(out)+'-'));
  const child = spawnSync(process.execPath,['node_modules/astro/bin/astro.mjs','build'],{
    stdio:process.env.CI ? 'ignore' : 'inherit',
    env:{...process.env,ASTRO_TELEMETRY_DISABLED:'1',PRESS_CONTENT:content,PRESS_DIST:stage}
  });
  if(child.error) throw child.error;
  if(child.status!==0) throw Error('Сборка Astro прервана');
  const pages = ['/','/archive/','/statistics/','/about/',...items.map(w=>'/publications/'+w.publicationDate.slice(0,4)+'/'+w.slug+'/')];
  const xml=pages.map(url=>'<url><loc>'+origin+url+'</loc></url>').join('\n');
  writeFileSync(join(stage,'sitemap.xml'),'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'+xml+'</urlset>');
  writeFileSync(join(stage,'robots.txt'),local?'User-agent: *\nDisallow: /\n':'User-agent: *\nAllow: /\nSitemap: '+origin+'/sitemap.xml\n');
  mkdirSync(join(stage,'media'),{recursive:true});
  const originals = new Set(items.flatMap(w=>[w.newspaperCrop,...(w.images||[]).map(i=>i.src)]).filter(Boolean));
  const crops = new Set(items.map(work => work.newspaperCrop).filter(Boolean));
  const responsive = new Set(items.flatMap(work => [
    work.newspaperCrop,
    work.images?.[0]?.src,
    ...(!work.newspaperCrop || work.content ? (work.images ?? []).map(image => image.src) : []),
  ]).filter(Boolean));
  for (const src of originals) {
    const file = join(content,src);
    copyFileSync(file,join(stage,src));
    if (crops.has(src)) {
      writeFileSync(join(stage, src.replace(/\.webp$/, '.pdf')), await newspaperPdf(file));
    }
    if (!responsive.has(src)) continue;
    const {width} = await sharp(file).metadata();
    for (const size of [480,960]) {
      if(width<=size) continue;
      const name = src.replace(/\.webp$/, '-'+size+'.webp');
      if(originals.has(name)) throw Error('Совпали имена копии и оригинала');
      writeFileSync(join(stage,name),await derive(file,size));
    }
  }
  await checkPublic(stage,content);
  if(existsSync(out)) {
    if(existsSync(previous)) rmSync(previous,{recursive:true});
    renameSync(out,previous);
  }
  try {renameSync(stage,out)} catch(e) {
    if(existsSync(previous)) renameSync(previous,out);
    throw e;
  }
  console.log(local?'Закрытый предпросмотр готов':'Сборка Pages проверена',items.length);
} finally {
  if(stage && existsSync(stage)) rmSync(stage,{recursive:true});
  rmSync(lock,{recursive:true});
}
