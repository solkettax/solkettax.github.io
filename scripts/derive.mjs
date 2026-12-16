import sharp from "sharp";
export async function derive(path, width) {
  return sharp(path).resize({width, withoutEnlargement: true}).webp({quality: 84}).toBuffer();
}
