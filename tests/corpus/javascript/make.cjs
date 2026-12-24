// Writes one small PDF per JavaScript library into tests/samples/javascript.
//   python -m tests.corpus.fonts && cd tests/corpus/javascript && npm install && npm run make
globalThis.regeneratorRuntime = require('regenerator-runtime'); // @pdf-lib/fontkit expects it
const fs = require('fs');
const path = require('path');
const { jsPDF } = require('jspdf');
const { PDFDocument } = require('pdf-lib');
const PDFKit = require('pdfkit');

const root = path.join(__dirname, '..', '..');
const font = (name) => fs.readFileSync(path.join(root, '.cache', 'fonts', 'static', `${name}-Regular.ttf`));
const save = (name, data) => fs.writeFileSync(path.join(root, 'samples', 'javascript', name), data);
const THAI = 'ภาษาไทย ที่นี่';
const HINDI = 'हिन्दी में किताब';
const ARABIC = 'اللغة العربية';

function jspdf(name, family, text) {
  const doc = new jsPDF({ compress: true });
  doc.addFileToVFS('f.ttf', font(family).toString('base64'));
  doc.addFont('f.ttf', family, 'normal');
  doc.setFont(family).setFontSize(30).text(text, 20, 30);
  save(name, Buffer.from(doc.output('arraybuffer')));
}

async function pdflib(name, family, text, options) {
  const doc = await PDFDocument.create();
  doc.registerFontkit(require('@pdf-lib/fontkit'));
  const embedded = await doc.embedFont(font(family), options);
  doc.addPage().drawText(text, { x: 50, y: 500, size: 30, font: embedded });
  save(name, await doc.save());
}

function pdfkit(name, family, text) {
  return new Promise((done) => {
    const doc = new PDFKit();
    const parts = [];
    doc.on('data', (d) => parts.push(d)).on('end', () => done(save(name, Buffer.concat(parts))));
    doc.font(font(family)).fontSize(30).text(text, 50, 60);
    doc.end();
  });
}

(async () => {
  jspdf('jspdf-thai.pdf', 'NotoSansThai', THAI);
  jspdf('jspdf-arabic.pdf', 'NotoNaskhArabic', ARABIC);
  await pdflib('pdflib-whole-font-thai.pdf', 'NotoSansThai', THAI);
  await pdflib('pdflib-subset-hindi.pdf', 'NotoSansDevanagari', HINDI, { subset: true });
  await pdflib('pdflib-subset-thai.pdf', 'NotoSansThai', THAI, { subset: true });
  await pdfkit('pdfkit-hindi.pdf', 'NotoSansDevanagari', HINDI);
  await pdfkit('pdfkit-thai.pdf', 'NotoSansThai', THAI);
  await pdfkit('pdfkit-arabic.pdf', 'NotoNaskhArabic', ARABIC);
})();
