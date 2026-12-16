import {defineConfig} from 'astro/config';

export default defineConfig({
  site:'https://solkettax.github.io',
  output:'static',
  trailingSlash:'always',
  outDir:process.env.PRESS_DIST || 'dist',
  build:{inlineStylesheets:'never'},
  devToolbar:{enabled:false},
  vite:{build:{sourcemap:false}}
});
