// content/keyword-articles/*.json -> content/article-shards/NNN.json.gz
// 글을 하나씩 import 하면 수만 편에서 빌드가 터진다. 빌드 직전에 압축 묶음으로 만들고
// 런타임은 필요한 묶음 하나만 읽는다. 해시 함수는 lib/keywordArticles.ts 와 같아야 한다.
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'

const SHARDS = 512
const SRC = path.join(process.cwd(), 'content', 'keyword-articles')
const OUT = path.join(process.cwd(), 'content', 'article-shards')

const shardOf = (key) => {
  let h = 2166136261
  for (let i = 0; i < key.length; i++) h = Math.imul(h ^ key.charCodeAt(i), 16777619)
  return (h >>> 0) % SHARDS
}

const buckets = Array.from({ length: SHARDS }, () => ({}))
let count = 0
const bad = []
for (const file of fs.readdirSync(SRC).sort()) {
  if (!file.endsWith('.json')) continue
  const name = file.slice(0, -5)
  let a
  try {
    let text = fs.readFileSync(path.join(SRC, file), 'utf8')
    if (text.charCodeAt(0) === 0xfeff) text = text.slice(1)
    a = JSON.parse(text)
  } catch {
    bad.push(file)
    continue
  }
  if (!a.title || !a.intro || !Array.isArray(a.sections) || !Array.isArray(a.faq)) {
    bad.push(file)
    continue
  }
  buckets[shardOf(name.replace(/\s+/g, '').toLowerCase())][name] = a
  count++
}

fs.rmSync(OUT, { recursive: true, force: true })
fs.mkdirSync(OUT, { recursive: true })
let bytes = 0
buckets.forEach((b, i) => {
  const gz = zlib.gzipSync(JSON.stringify(b), { level: 9 })
  bytes += gz.length
  fs.writeFileSync(path.join(OUT, i + '.json.gz'), gz)
})
console.log('article shards:', count, 'articles,', (bytes / 1e6).toFixed(1), 'MB,', bad.length, 'skipped', bad.slice(0, 5))
