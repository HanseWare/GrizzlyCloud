export type Paper = {
  width: number
  height: number
  left: number
  top: number
  gapX: number
  gapY: number
  shape: 'circle' | 'round' | 'rect'
  caption: boolean
  lines: boolean
  crop: boolean
}
export type Sticker = { src: string; title: string }
export const pageWidth = 210
export const pageHeight = 297
export function layout(p: Paper) {
  if (
    ![p.width, p.height, p.left, p.top, p.gapX, p.gapY].every(
      (value) => Number.isFinite(value) && value >= 0,
    ) ||
    p.width < 10 ||
    p.height < 10
  )
    return []
  const width = p.width
  const height = p.shape === 'circle' ? width : p.height
  const columns = Math.floor((pageWidth - p.left * 2 + p.gapX + 0.000001) / (width + p.gapX))
  const rows = Math.floor((pageHeight - p.top * 2 + p.gapY + 0.000001) / (height + p.gapY))
  if (columns <= 0 || rows <= 0) return []
  return Array.from({ length: columns * rows }, (_, i) => ({
    width,
    height,
    x: p.left + (i % columns) * (width + p.gapX),
    y: p.top + Math.floor(i / columns) * (height + p.gapY),
  }))
}
export function paint(
  canvas: HTMLCanvasElement,
  paper: Paper,
  stickers: Record<number, Sticker>,
  images: Map<string, HTMLImageElement>,
  high = false,
) {
  const scale = high ? 12 : 5
  canvas.width = pageWidth * scale
  canvas.height = pageHeight * scale
  const ctx = canvas.getContext('2d')!
  ctx.scale(scale, scale)
  ctx.fillStyle = 'white'
  ctx.fillRect(0, 0, pageWidth, pageHeight)
  layout(paper).forEach(({ x, y, width: w, height: h }, i) => {
    const sticker = stickers[i]
    const image = images.get(sticker?.src)
    const title = paper.caption ? sticker?.title : ''
    ctx.save()
    ctx.translate(x, y)
    ctx.beginPath()
    ctx.roundRect(0, 0, w, h, paper.shape === 'round' ? 2 : paper.shape === 'circle' ? w / 2 : 0)
    ctx.save()
    ctx.clip()
    if (image?.naturalWidth) {
      const imageH = h - (title ? h * 0.19 : 0)
      const fit = paper.crop ? Math.max : Math.min
      const ratio = fit(w / image.naturalWidth, imageH / image.naturalHeight)
      const dw = image.naturalWidth * ratio,
        dh = image.naturalHeight * ratio
      ctx.drawImage(image, (w - dw) / 2, (imageH - dh) / 2, dw, dh)
    }
    if (title) {
      const cy = image?.naturalWidth ? (paper.shape === 'circle' ? 0.79 : 0.885) * h : h / 2
      ctx.fillStyle = 'rgba(255,255,255,.92)'
      ctx.fillRect(0, cy - h * 0.105, w, h * 0.21)
      ctx.fillStyle = '#10213b'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.font = 'bold ' + Math.min(h * 0.135, 4.4) + 'px sans-serif'
      ctx.fillText(title, w / 2, cy, paper.shape === 'circle' ? w * 0.67 : w * 0.91)
    }
    ctx.restore()
    if (paper.lines || !high) {
      ctx.strokeStyle = paper.lines ? '#828c99' : '#c6ccd8'
      ctx.lineWidth = high ? 0.13 : 0.25
      if (!paper.lines) ctx.setLineDash([0.7, 0.7])
      ctx.stroke()
    }
    ctx.restore()
  })
}
// One 300 dpi JPEG page, with physical units expressed in PDF points.
export function documentPdf(jpeg: Uint8Array, width: number, height: number) {
  const points = (mm: number) => ((mm * 72) / 25.4).toFixed(4)
  const w = points(pageWidth),
    h = points(pageHeight)
  const data: BlobPart[] = []
  let pos = 0
  const offsets: number[] = []
  const write = (s: string) => {
    data.push(s)
    pos += s.length
  }
  const object = (n: number, s: string) => {
    offsets.push(pos)
    write(n + ' 0 obj\n' + s + '\nendobj\n')
  }
  write('%PDF-1.4\n')
  object(1, '<< /Type /Catalog /Pages 2 0 R >>')
  object(2, '<< /Type /Pages /Kids [3 0 R] /Count 1 >>')
  object(
    3,
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ' +
      w +
      ' ' +
      h +
      '] /Resources << /XObject << /Image 4 0 R >> >> /Contents 5 0 R >>',
  )
  offsets.push(pos)
  write(
    '4 0 obj\n<< /Type /XObject /Subtype /Image /Width ' +
      width +
      ' /Height ' +
      height +
      ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' +
      jpeg.length +
      ' >>\nstream\n',
  )
  data.push(new Uint8Array(jpeg))
  pos += jpeg.length
  write('\nendstream\nendobj\n')
  const drawing = 'q ' + w + ' 0 0 ' + h + ' 0 0 cm /Image Do Q'
  object(5, '<< /Length ' + drawing.length + ' >>\nstream\n' + drawing + '\nendstream')
  const xref = pos
  write('xref\n0 6\n0000000000 65535 f \n')
  for (const offset of offsets) write(String(offset).padStart(10, '0') + ' 00000 n \n')
  write('trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n')
  return new Blob(data, { type: 'application/pdf' })
}
