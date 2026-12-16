import { PDFDocument } from 'pdf-lib';
import sharp from 'sharp';

// Build from the already-redacted raster, with no imported PDF objects or text layer.
export async function newspaperPdf(path) {
  const image = await sharp(path).flatten({ background: '#ffffff' }).jpeg({ quality: 93 }).toBuffer();
  const pdf = await PDFDocument.create({ updateMetadata: false });
  pdf.setTitle('PRESS');
  const picture = await pdf.embedJpg(image);
  const scale = 720 / Math.max(picture.width, picture.height);
  const { width, height } = picture.scale(scale);
  const page = pdf.addPage([width, height]);
  page.drawImage(picture, { x: 0, y: 0, width, height });
  return Buffer.from(await pdf.save({ useObjectStreams: false }));
}
