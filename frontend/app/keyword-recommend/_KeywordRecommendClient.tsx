'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import UpgradeModal from '@/components/UpgradeModal'
import { getKeywordDeep, type KeywordDeepJob, type KeywordDeepResult } from '@/lib/api/blog'
import { errorMessage, limitHitFromError } from '@/lib/api/errors'
import { startRecommend, type RecommendRun } from '@/lib/api/keywordRecommend'
import type { LimitHit } from '@/lib/api/limits'
import { useAuthStore } from '@/lib/stores/auth'

type Verdict = KeywordDeepResult['verdict']

const VERDICT: Record<Verdict, { label: string; tone: string; order: number }> = {
  likely: { label: '노려볼 만함', tone: 'bg-emerald-50 text-emerald-700 border-emerald-200', order: 0 },
  contested: { label: '경합', tone: 'bg-amber-50 text-amber-800 border-amber-200', order: 1 },
  already_ranked: { label: '이미 1페이지', tone: 'bg-blue-50 text-blue-700 border-blue-200', order: 2 },
  unlikely: { label: '현재는 어려움', tone: 'bg-gray-100 text-gray-600 border-gray-200', order: 4 },
  unknown: { label: '판정 불가', tone: 'bg-gray-100 text-gray-400 border-gray-200', order: 5 },
}

const storageKey = (userId: unknown) => `keyword_recommend_run_${userId}`
const finished = (job?: KeywordDeepJob | 'gone') =>
  job === 'gone' || job?.status === 'done' || job?.status === 'error'

export default function KeywordRecommendClient() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const userId = useAuthStore((s) => s.user?.id)
  const [input, setInput] = useState('')
  const [run, setRun] = useState<RecommendRun | null>(null)
  const [jobs, setJobs] = useState<Record<string, KeywordDeepJob | 'gone'>>({})
  const [tick, setTick] = useState(0)
  const [starting, setStarting] = useState(false)
  const [limit, setLimit] = useState<LimitHit | null>(null)

  // 몇 분 걸리는 작업이라 화면을 떠났다 돌아와도 이어서 보여준다
  useEffect(() => {
    if (!userId) return
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey(userId)) || 'null')
      if (saved && Date.now() - saved.at < 55 * 60_000) {
        setRun(saved.run)
        setInput(saved.run.blog_id)
      }
    } catch {
      /* 저장된 값이 깨졌으면 새로 시작하면 된다 */
    }
  }, [userId])

  const waiting = run?.keywords.filter((k) => !finished(jobs[k.job_id])) ?? []

  useEffect(() => {
    if (waiting.length === 0) return
    const timer = setTimeout(
      async () => {
        const updates = await Promise.all(
          waiting.map(async (k) => {
            try {
              return [k.job_id, await getKeywordDeep(k.job_id)] as const
            } catch (error) {
              const status = (error as { response?: { status?: number } })?.response?.status
              return status === 404 ? ([k.job_id, 'gone'] as const) : null
            }
          })
        )
        setJobs((prev) => ({ ...prev, ...Object.fromEntries(updates.filter((u) => u !== null)) }))
        setTick((t) => t + 1)
      },
      tick === 0 ? 0 : 5000
    )
    return () => clearTimeout(timer)
    // waiting 은 run·jobs 에서 나온다. tick 이 매 회차를 다시 건다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, tick])

  const onStart = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim() || starting) return
    setStarting(true)
    try {
      const next = await startRecommend(input.trim())
      setJobs({})
      setTick(0)
      setRun(next)
      localStorage.setItem(storageKey(userId), JSON.stringify({ at: Date.now(), run: next }))
    } catch (error) {
      const hit = limitHitFromError(error)
      if (hit) setLimit(hit)
      else toast.error(errorMessage(error, '추천을 시작하지 못했습니다. 잠시 후 다시 시도해주세요.'))
    } finally {
      setStarting(false)
    }
  }

  const rows = (run?.keywords ?? [])
    .map((k) => {
      const job = jobs[k.job_id]
      const result = job && job !== 'gone' && job.status === 'done' ? job.result : null
      const verdict: Verdict | null = result ? result.verdict : finished(job) ? 'unknown' : null
      return { ...k, job, result, verdict }
    })
    .sort(
      (a, b) =>
        (a.verdict ? VERDICT[a.verdict].order : 3) - (b.verdict ? VERDICT[b.verdict].order : 3) ||
        (b.result?.probability ?? 0) - (a.result?.probability ?? 0)
    )
  // 못 잰 것을 '권할 키워드 없음'이라고 말하지 않는다
  const summary = rows.every((r) => r.verdict === 'unknown')
    ? '판정하지 못했습니다. 잠시 후 다시 추천받아 주세요.'
    : rows.some((r) => r.verdict === 'likely' || r.verdict === 'contested')
      ? `${rows.length}개 키워드 판정이 끝났습니다. 순위를 보장하는 값이 아니라 지금 1페이지와 비교한 예측입니다.`
      : '이번 후보 중에는 새로 권할 만한 키워드가 없었습니다. 새 주제의 글을 쓴 뒤 다시 확인해 보세요.'

  return (
    <div className="bg-gradient-to-b from-[#F5F7FA] to-white">
      <div className="max-w-3xl mx-auto px-4 pt-28 pb-12">
        <h1 className="text-3xl font-bold text-gray-900 mb-2">내 블로그 맞춤 키워드 추천</h1>
        <p className="text-gray-600 mb-6">
          내 글 주제에서 검색 수요가 있는 키워드를 고르고, 실제 1페이지와 비교해 노려볼 만한지 판정합니다.
        </p>

        {isAuthenticated ? (
          <form onSubmit={onStart} className="flex flex-col sm:flex-row gap-2 mb-8">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              aria-label="블로그 주소 또는 아이디"
              placeholder="블로그 주소 또는 아이디"
              className="flex-1 px-4 py-3 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
            />
            <button
              disabled={starting || waiting.length > 0 || !input.trim()}
              className="px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold disabled:opacity-50"
            >
              {starting ? '후보 고르는 중…' : waiting.length > 0 ? '판정 중…' : '추천받기'}
            </button>
          </form>
        ) : (
          <div className="bg-white rounded-2xl border border-gray-200 p-6 mb-8 text-center">
            <p className="text-gray-700 mb-4">무료 회원은 한 번에 3개 키워드까지 추천받을 수 있습니다.</p>
            <Link
              href="/login?next=/keyword-recommend"
              className="inline-block px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold"
            >
              로그인하고 추천받기
            </Link>
          </div>
        )}

        {run && (
          <section className="bg-white rounded-2xl border border-gray-200" aria-live="polite">
            <p className="px-5 py-4 border-b border-gray-100 text-sm text-gray-600">
              {waiting.length > 0
                ? `${rows.length}개 중 ${rows.length - waiting.length}개 판정 완료. 키워드 하나에 몇 분 걸릴 수 있습니다. 화면을 닫아도 계속 진행됩니다.`
                : summary}
            </p>
            <ul className="divide-y divide-gray-100">
              {rows.map((r) => (
                <li key={r.job_id} className="p-5">
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-gray-900 flex-1 truncate">{r.keyword}</span>
                    {r.verdict ? (
                      <span className={`px-2 py-0.5 rounded-md border text-xs font-bold ${VERDICT[r.verdict].tone}`}>
                        {VERDICT[r.verdict].label}
                      </span>
                    ) : (
                      <span className="text-xs text-gray-400 inline-flex items-center gap-1">
                        <Loader2 className="w-3 h-3 animate-spin" />
                        {r.job && r.job !== 'gone' && r.job.status === 'running' ? '채점 중' : '대기 중'}
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-gray-500 mt-1">
                    월 검색 {r.volume.toLocaleString()}회
                    {r.result?.probability != null &&
                      r.verdict !== 'already_ranked' &&
                      ` · 1페이지 예측 ${Math.round(r.result.probability * 100)}%`}
                  </p>
                  {r.result && r.result.reasons.length > 0 && (
                    <ul className="mt-2 space-y-1 text-sm text-gray-600 list-disc list-inside">
                      {r.result.reasons.slice(0, 3).map((reason, i) => (
                        <li key={i}>{reason}</li>
                      ))}
                    </ul>
                  )}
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
