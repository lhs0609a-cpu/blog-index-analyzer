// 키워드별 가이드 글. 원본은 content/keyword-articles/<키워드>.json 이고,
// 빌드 때 scripts/build-article-shards.mjs 가 content/article-shards/ 로 묶는다.
// 새 글은 JSON 파일만 추가하면 된다. 서버에서만 불러야 한다.
import fs from 'fs'
import path from 'path'
import zlib from 'zlib'

export interface KeywordArticle {
  slug: string
  keyword: string
  title: string
  intro: string
  sections: { heading: string; body: string[] }[]
  faq: { q: string; a: string }[]
  data_note: string
}

const SHARDS = 512

function shardOf(key: string): number {
  let h = 2166136261
  for (let i = 0; i < key.length; i++) h = Math.imul(h ^ key.charCodeAt(i), 16777619)
  return (h >>> 0) % SHARDS
}

function readShard(index: number): Record<string, KeywordArticle> {
  const file = path.join(process.cwd(), 'content', 'article-shards', `${index}.json.gz`)
  try {
    return JSON.parse(zlib.gunzipSync(fs.readFileSync(file)).toString('utf8'))
  } catch (e) {
    // 묶음이 없으면 글 없이 페이지를 그린다. 조용히 넘기면 모르므로 로그는 남긴다.
    console.error('article shard read failed', file, e)
    return {}
  }
}

// 키는 파일명(공백 없음)이다. 백엔드 키워드는 대소문자·공백이 다를 수 있어
// (keywordstool 은 'CHATGPT무료', 자동완성은 'chatgpt 무료') 소문자로 한 번 더 찾는다.
export function getKeywordArticle(keyword: string): KeywordArticle | null {
  if (!keyword) return null
  const compact = keyword.replace(/\s+/g, '')
  const lower = compact.toLowerCase()
  const shard = readShard(shardOf(lower))
  const own = (k: string) => (Object.prototype.hasOwnProperty.call(shard, k) ? shard[k] : undefined)
  const hit = own(keyword) ?? own(compact) ?? own(lower)
  if (hit) return hit
  const name = Object.keys(shard).find((k) => k.replace(/\s+/g, '').toLowerCase() === lower)
  return name ? shard[name] : null
}
