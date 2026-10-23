// Audit: find src files that are never imported anywhere in src
const fs = require('fs')
const path = require('path')

const srcRoot = path.resolve(__dirname, '..', 'frontend', 'src')
const files = []
;(function walk(dir) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, ent.name)
    if (ent.isDirectory()) walk(p)
    else if (/\.(ts|tsx)$/.test(ent.name)) files.push(p)
  }
})(srcRoot)

const contents = {}
for (const f of files) contents[f] = fs.readFileSync(f, 'utf8')
const allText = Object.values(contents).join('\n')

const results = { dead: [], onlySelfImport: [] }
const skipBase = new Set(['main', 'App', 'AdminApp', 'RuntimeApp', 'index'])

for (const f of files) {
  const base = path.basename(f).replace(/\.(ts|tsx)$/, '')
  if (skipBase.has(base)) continue
  const text = contents[f]
  const hasExport = /\bexport\s/.test(text)
  if (!hasExport) continue
  // count import references to this module from anywhere in src
  const re = new RegExp(`(from\\s+['"][^'"]*${escapeRe(base)}['"]|import\\(\\s*['"][^'"]*${escapeRe(base)}['"]|require\\(['"][^'"]*${escapeRe(base)}['"])`)
  const matches = allText.match(new RegExp(re.source, 'g')) || []
  const selfMatches = (text.match(re) || []).length
  const external = matches.length - selfMatches
  if (external <= 0) {
    results.dead.push({ rel: path.relative(srcRoot, f).replace(/\\/g, '/'), refs: matches.length, self: selfMatches })
  }
}

function escapeRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') }

console.log('=== Files with NO external imports in src (dead-code candidates) ===')
for (const r of results.dead) console.log(`${r.refs} ref(s) (self:${r.self})  ${r.rel}`)
console.log(`\nTotal: ${results.dead.length}`)
