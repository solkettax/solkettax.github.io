import {defineConfig} from 'astro/config';
import {pathToFileURL} from 'node:url';
import {resolve,sep} from 'node:path';

export default defineConfig({
  site:'https://solkettax.github.io',
  output:'static',
  trailingSlash:'always',
  outDir:pathToFileURL(resolve(process.env.PRESS_DIST || 'dist')+sep),
  build:{inlineStylesheets:'never'},
  devToolbar:{enabled:false},
  vite:{build:{sourcemap:false}}
});
