'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { ChevronDown, ExternalLink, Loader2, Trash2 } from 'lucide-react'
import toast from 'react-hot-toast'
import UpgradeModal from '@/components/UpgradeModal'
import {
  getScan,
  getTargets,
  startScan,
  trackKeywords,
  untrackKeyword,
  type CitationSource,
  type CitationState,
  type RadarScan,
  type RadarTargets,
} from '@/lib/api/citationRadar'
import { errorMessage, limitHitFromError } from '@/lib/api/errors'
import type { LimitHit } from '@/lib/api/limits'
import { useAuthStore } from '@/lib/stores/auth'

const STATE: Record<CitationState, { label: string; tone: string }> = {
  cited: { label: '인용됨', tone: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  not_cited: { label: '인용 안 됨', tone: 'bg-amber-50 text-amber-800 border-amber-200' },
  no_answer: { label: 'AI 답변 없음', tone: 'bg-gray-100 text-gray-600 border-gray-200' },
  failed: { label: '확인 실패', tone: 'bg-gray-100 text-gray-400 border-gray-200' },
  pending: { label: '확인 대기', tone: 'bg-blue-50 text-blue-700 border-blue-200' },
}

function Badge({ state }: { state: CitationState }) {
  return (
    <span className={`shrink-0 px-2 py-0.5 rounded-md border text-xs font-bold ${STATE[state].tone}`}>
      {STATE[state].label}
    </span>
  )
}

function Sources({ sources, blogId }: { sources: CitationSource[]; blogId: string }) {
  if (sources.length === 0) return null
  return (
    <details className="mt-2 group">
      <summary className="list-none cursor-pointer text-xs text-gray-500 inline-flex items-center gap-1">
        지금 인용되는 글 {sources.length}개 <ChevronDown className="w-3 h-3 group-open:rotate-180" />
      </summary>
      <ul className="mt-2 space-y-1.5">
        {sources.map((s, i) => (
          <li key={i} className="text-sm">
            <a
              href={s.url}
              target="_blank"
              rel="noopener noreferrer"
              className={`inline-flex items-start gap-1 hover:text-[#0064FF] ${
                s.blog_id === blogId ? 'font-bold text-emerald-700' : 'text-gray-700'
              }`}
            >
              {s.title || s.url}
              <ExternalLink className="w-3 h-3 mt-1 shrink-0 opacity-50" />
            </a>
          </li>
        ))}
      </ul>
    </details>
  )
}

export default function CitationRadarClient() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const [input, setInput] = useState('')
  const [scan, setScan] = useState<RadarScan | null>(null)
  const [starting, setStarting] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [mine, setMine] = useState<RadarTargets | null>(null)
  const [mineFailed, setMineFailed] = useState(false)
  const [limit, setLimit] = useState<LimitHit | null>(null)
  const [saving, setSaving] = useState(false)
  const pollFailures = useRef(0)

  const loadMine = useCallback(async () => {
    try {
      setMine(await getTargets())
      setMineFailed(false)
    } catch {
      setMineFailed(true)
    }
  }, [])

  useEffect(() => {
    if (isAuthenticated) loadMine()
    else setMine(null)
  }, [isAuthenticated, loadMine])

  const active = scan?.status === 'queued' || scan?.status === 'running'
  useEffect(() => {
    if (!scan || !active) return
    const timer = setTimeout(async () => {
      try {
        const next = await getScan(scan.id)
        pollFailures.current = 0
        setScan(next)
        // 끝나면 인용되고 있는 것부터 골라 둔다 — 잃을 게 있는 키워드가 지켜볼 키워드다
        if (next.status === 'done') {
          setSelected(new Set(next.results.filter((r) => r.state === 'cited').map((r) => r.keyword)))
        }
      } catch (error) {
        const gone = (error as { response?: { status?: number } })?.response?.status === 404
        pollFailures.current += 1
        if (gone || pollFailures.current >= 5) {
          setScan(null)
          toast.error(errorMessage(error, '결과를 불러오지 못했습니다. 다시 확인해주세요.'))
        } else {
          setScan({ ...scan }) // 다음 폴링을 다시 건다
        }
      }
    }, 2000)
    return () => clearTimeout(timer)
  }, [scan, active])

  const onScan = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim() || starting) return
    setStarting(true)
    pollFailures.current = 0
    try {
      const started = await startScan(input.trim())
      setScan(started)
      setSelected(new Set(started.results.filter((r) => r.state === 'cited').map((r) => r.keyword)))
    } catch (error) {
      const hit = limitHitFromError(error)
      if (hit) setLimit(hit)
      else toast.error(errorMessage(error, '확인을 시작하지 못했습니다. 잠시 후 다시 시도해주세요.'))
    } finally {
      setStarting(false)
    }
  }

  const onTrack = async () => {
    if (!scan || selected.size === 0) return
    setSaving(true)
    try {
      const r = await trackKeywords(scan.blog_id, Array.from(selected))
      toast.success(
        r.skipped > 0
          ? `${r.added}개 등록, ${r.skipped}개는 이미 있거나 한도(${r.limit}개)를 넘어 제외했습니다`
          : `${r.added}개 키워드를 지켜봅니다`
      )
      await loadMine()
    } catch (error) {
      toast.error(errorMessage(error, '등록하지 못했습니다.'))
    } finally {
      setSaving(false)
    }
  }

  const onUntrack = async (id: number) => {
    try {
      await untrackKeyword(id)
      await loadMine()
    } catch (error) {
      toast.error(errorMessage(error, '삭제하지 못했습니다.'))
    }
  }

  const toggle = (keyword: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (!next.delete(keyword)) next.add(keyword)
      return next
    })

  const count = (s: CitationState) => scan?.results.filter((r) => r.state === s).length ?? 0
  const canTrack = (mine?.limit ?? 0) > 0

  return (
    <div className="bg-gradient-to-b from-[#F5F7FA] to-white">
      <div className="max-w-3xl mx-auto px-4 pt-28 pb-12">
        <h1 className="text-3xl font-bold text-gray-900 mb-2">AI 인용 레이더</h1>
        <p className="text-gray-600 mb-6">네이버 AI 브리핑이 내 글을 출처로 쓰는지, 최근 글 키워드로 확인합니다.</p>

        <form onSubmit={onScan} className="flex flex-col sm:flex-row gap-2 mb-8">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            aria-label="블로그 주소 또는 아이디"
            placeholder="블로그 주소 또는 아이디"
            className="flex-1 px-4 py-3 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
          />
          <button
            disabled={starting || active || !input.trim()}
            className="px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold disabled:opacity-50"
          >
            {starting || active ? '확인 중…' : '확인하기'}
          </button>
        </form>

        {scan && (
          <section className="bg-white rounded-2xl border border-gray-200 p-5 mb-10" aria-live="polite">
            <h2 className="font-bold text-gray-900">
              {scan.status === 'failed'
                ? '검색 결과를 읽지 못했습니다. 잠시 후 다시 시도해주세요.'
                : active
                  ? `${scan.total}개 중 ${scan.results.length}개 확인`
                  : `인용됨 ${count('cited')}개 · 인용 안 됨 ${count('not_cited')}개 · AI 답변 없음 ${count('no_answer')}개`}
              {active && <Loader2 className="inline w-4 h-4 ml-2 animate-spin text-[#0064FF]" />}
            </h2>

            <ul className="divide-y divide-gray-100 mt-3">
              {scan.results.map((r) => (
                <li key={r.keyword} className="py-3 flex items-start gap-3">
                  {canTrack && scan.status === 'done' && (
                    <input
                      type="checkbox"
                      aria-label={`${r.keyword} 지켜보기`}
                      checked={selected.has(r.keyword)}
                      onChange={() => toggle(r.keyword)}
                      className="mt-1 w-4 h-4 accent-[#0064FF]"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium text-gray-900 truncate">{r.keyword}</span>
                      <Badge state={r.state} />
                    </div>
                    <p className="text-xs text-gray-400 truncate mt-0.5">{r.post_title}</p>
                    {r.state === 'not_cited' && (r.blog_source_count ?? 0) >= 2 && (
                      <p className="text-xs text-[#0064FF] mt-1">
                        다른 블로그 글 {r.blog_source_count}개가 인용되고 있어, 블로그 글도 출처로 쓰이는 키워드입니다
                      </p>
                    )}
                    <Sources sources={r.sources} blogId={scan.blog_id} />
                  </div>
                </li>
              ))}
            </ul>

            {scan.status === 'done' && (
              <div className="mt-4 pt-4 border-t border-gray-100">
                {canTrack ? (
                  <button
                    onClick={onTrack}
                    disabled={saving || selected.size === 0}
                    className="w-full py-3 rounded-xl bg-gray-900 text-white font-bold disabled:opacity-40"
                  >
                    고른 키워드 {selected.size}개 지켜보기
                  </button>
                ) : (
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <p className="text-sm text-gray-600">
                      인용은 수시로 바뀝니다. 베이직부터 자동으로 다시 확인하고, 빠지면 알려 드립니다.
                    </p>
                    <Link
                      href={isAuthenticated ? '/pricing' : '/register?next=/citation-radar'}
                      className="shrink-0 px-5 py-2.5 rounded-xl bg-gray-900 text-white text-sm font-bold text-center"
                    >
                      {isAuthenticated ? '요금제 보기' : '회원가입'}
                    </Link>
                  </div>
                )}
              </div>
            )}
          </section>
        )}

        {isAuthenticated && mineFailed && (
          <p className="text-sm text-gray-500">지켜보는 키워드를 불러오지 못했습니다. 새로고침 해주세요.</p>
        )}

        {mine && mine.targets.length > 0 && (
          <section>
            <div className="flex items-baseline justify-between mb-3">
              <h2 className="text-lg font-bold text-gray-900">지켜보는 키워드</h2>
              <span className="text-sm text-gray-500">
                {mine.targets.length}/{mine.limit}개{mine.every_days > 0 && ` · ${mine.every_days === 1 ? '매일' : `${mine.every_days}일마다`} 확인`}
              </span>
            </div>
            <ul className="bg-white rounded-2xl border border-gray-200 divide-y divide-gray-100">
              {mine.targets.map((t) => (
                <li key={t.id} className="p-4">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-gray-900 truncate flex-1">{t.keyword}</span>
                    <Badge state={t.state} />
                    <button
                      onClick={() => onUntrack(t.id)}
                      aria-label={`${t.keyword} 그만 보기`}
                      className="p-1 text-gray-300 hover:text-red-500"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                  <p className="text-xs text-gray-400 mt-1">
                    {t.blog_id}
                    {t.last_checked_at && ` · ${new Date(t.last_checked_at).toLocaleDateString('ko-KR')} 확인`}
                    {t.paused && ' · 현재 요금제 한도를 넘어 확인을 멈췄습니다'}
                  </p>
                  {t.history.length > 1 && (
                    <div
                      className="flex gap-1 mt-2"
                      role="img"
                      aria-label={`최근 ${t.history.length}회 중 ${t.history.filter((h) => h.cited).length}회 인용`}
                    >
                      {t.history.map((h, i) => (
                        <span
                          key={i}
                          title={`${new Date(h.at).toLocaleDateString('ko-KR')} ${
                            !h.has_answer ? 'AI 답변 없음' : h.cited ? '인용됨' : '인용 안 됨'
                          }`}
                          className={`w-2 h-4 rounded-sm ${
                            !h.has_answer ? 'bg-gray-200' : h.cited ? 'bg-emerald-500' : 'bg-amber-300'
                          }`}
                        />
                      ))}
                    </div>
                  )}
                  <Sources sources={t.sources} blogId={t.blog_id} />
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      <UpgradeModal
        isOpen={limit !== null}
        onClose={() => setLimit(null)}
        feature="keyword_search"
        audience={limit?.audience}
        maxUsage={limit?.limit}
        recentBlockDays={limit?.recentBlockDays}
      />
    </div>
  )
}
