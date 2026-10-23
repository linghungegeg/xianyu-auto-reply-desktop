// Measure raw + gzip sizes of dist assets
const fs = require('fs')
const path = require('path')
const zlib = require('zlib')

const dir = path.resolve(__dirname, '..', 'frontend', 'dist')
const rows = []
;(function walk(d) {
  for (const ent of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, ent.name)
    if (ent.isDirectory()) walk(p)
    else {
      const buf = fs.readFileSync(p)
      let gz = 0
      try { gz = zlib.gzipSync(buf, { level: 9 }).length } catch {}
      rows.push({ KB: Math.round(buf.length / 1024), GZ: Math.round(gz / 1024), ext: path.extname(ent.name), rel: path.relative(dir, p).replace(/\\/g, '/') })
    }
  }
})(dir)

const js = rows.filter(r => r.ext === '.js')
const css = rows.filter(r => r.ext === '.css')
const other = rows.filter(r => !['.js', '.css'].includes(r.ext))
const sum = (arr, k) => arr.reduce((a, b) => a + b[k], 0)

console.log('=== TOP JS chunks (raw/gzip KB) ===')
js.sort((a, b) => b.KB - a.KB).slice(0, 18).forEach(r => console.log(`${String(r.KB).padStart(5)}  ${String(r.GZ).padStart(4)} gz  ${r.rel}`))
console.log(`JS total: ${js.length} chunks, ${sum(js, 'KB')} KB raw / ${sum(js, 'GZ')} KB gz`)
console.log(`CSS total: ${css.length} files, ${sum(css, 'KB')} KB raw / ${sum(css, 'GZ')} KB gz`)
console.log('=== TOP other assets ===')
other.sort((a, b) => b.KB - a.KB).slice(0, 12).forEach(r => console.log(`${String(r.KB).padStart(5)} KB  ${r.rel}`))
console.log(`Other total: ${sum(other, 'KB')} KB`)
console.log(`DIST grand total: ${sum(rows, 'KB')} KB raw / ${sum(rows, 'GZ')} KB gz`)
