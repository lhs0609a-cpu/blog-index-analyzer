'use client'

/**
 * 업체용 — 내 블로그끼리 겹치는 글 진단.
 *
 * 매출이 실제로 나온 유일한 세그먼트가 블로그 여러 개를 굴리는 업체다
 * (2026-12-01 실측: 결제 고객 한 명의 블로그 10개 사이 쌍둥이 제목 769쌍).
 * 무료 회원에게도 총계와 상위 3쌍은 보여 준다 — 숫자 자체가 결제 이유다.
 */
import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { ArrowLeft, Copy, Layers, Lock, Loader2, RefreshCw, ExternalLink } from 'lucide-react'
import { useAuthStore } from '@/lib/stores/auth'
import { getFleetOverlap, type FleetOverlap } from '@/lib/api/fleet'
import { track } from '@/lib/analytics/track'

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-2xl bg-white border border-gray-200 p-5">
      <div className="text-sm text-gray-500 mb-1">{label}</div>
      <div className="text-3xl font-bold text-gray-900">{value}</div>
      {sub && <div className="text-xs text-gray-400 mt-1">{sub}</div>}
    </div>
  )
}

export default function FleetPage() {
  const router = useRouter()
  const { isAuthenticated, user } = useAuthStore()
  const [data, setData] = useState<FleetOverlap | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = async (refresh = false) => {
    setLoading(true)
    setError(null)
    try {
      setData(await getFleetOverlap(refresh))
    } catch {
      setError('진단을 불러오지 못했습니다. 잠시 후 다시 시도해주세요.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (!isAuthenticated) {
      router.push('/login?next=' + encodeURIComponent('/dashboard/fleet'))
      return
    }
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated])

  const unlock = () => {
    track('fleet_unlock_click', {
      userId: user?.id,
      props: { blogs: data?.blogs_saved ?? 0, twins: data?.twins_total ?? 0 },
    })
    router.push('/pricing?from=fleet')
  }

  const lockedTwins = Math.max(0, (data?.twins_total ?? 0) - (data?.twins?.length ?? 0))

  return (
    <div className="min-h-screen bg-[#fafafa] pt-24">
      <div className="container mx-auto px-4 py-8 max-w-5xl">
        <Link href="/dashboard" className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-800 mb-6">
          <ArrowLeft className="w-4 h-4" /> 대시보드
        </Link>

        <div className="flex items-start justify-between gap-4 mb-2">
          <h1 className="text-2xl md:text-3xl font-bold text-gray-900 flex items-center gap-2">
            <Layers className="w-7 h-7 text-[#0064FF]" />
            내 블로그끼리 겹치는 글
          </h1>
          {data?.unlocked && (
            <button
              onClick={() => load(true)}
              disabled={loading}
              className="flex items-center gap-1 text-sm px-3 py-2 rounded-lg border border-gray-200 bg-white hover:bg-gray-50"
            >
              <RefreshCw className={'w-4 h-4 ' + (loading ? 'animate-spin' : '')} /> 다시 진단
            </button>
          )}
        </div>
        <p className="text-gray-600 mb-8">
          서로 다른 내 블로그가 거의 같은 제목으로 글을 쓰면 같은 검색어에서 내 블로그끼리 자리를 다투고,
          유사문서로 묶여 한쪽이 누락될 수 있습니다.
        </p>

        {loading && !data && (
          <div className="flex flex-col items-center py-24 text-gray-500">
            <Loader2 className="w-8 h-8 animate-spin text-[#0064FF] mb-3" />
            저장한 블로그의 최근 글을 모두 읽는 중입니다 (블로그당 최대 50개)...
          </div>
        )}

        {error && <div className="rounded-xl bg-red-50 text-red-700 p-4">{error}</div>}

        {data && !data.eligible && (
          <div className="rounded-2xl bg-white border border-gray-200 p-8 text-center">
            <p className="text-gray-700 mb-4">
              블로그를 2개 이상 저장하면 블로그끼리 겹치는 글을 찾아 드립니다. (지금 {data.blogs_saved}개)
            </p>
            <Link href="/analyze" className="inline-block px-5 py-2.5 rounded-full bg-[#0064FF] text-white font-semibold">
              블로그 추가하기
            </Link>
          </div>
        )}

        {data?.eligible && (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-8">
              <Stat label="쌍둥이 글" value={(data.twins_total ?? 0).toLocaleString() + '쌍'} sub="다른 블로그에 거의 같은 제목" />
              <Stat label="겹치는 키워드" value={(data.shared_keywords_total ?? 0).toLocaleString() + '개'} sub="2개 이상 블로그가 제목에 사용" />
              <Stat
                label="진단 범위"
                value={(data.blogs_checked ?? 0) + '개 블로그'}
                sub={'최근 글 ' + (data.posts_checked ?? 0).toLocaleString() + '개 기준' + (data.blogs_capped ? ' · 최대 30개 블로그' : '')}
              />
            </div>

            {(data.blogs_failed?.length ?? 0) > 0 && (
              <p className="text-xs text-gray-400 mb-4">글을 읽지 못한 블로그: {data.blogs_failed!.join(', ')}</p>
            )}

            <h2 className="text-lg font-semibold text-gray-900 mb-3 flex items-center gap-2">
              <Copy className="w-5 h-5 text-gray-500" /> 쌍둥이 글
            </h2>
            {(data.twins_total ?? 0) === 0 ? (
              <div className="rounded-2xl bg-white border border-gray-200 p-6 text-gray-600 mb-8">
                최근 글 기준으로 블로그끼리 거의 같은 제목은 없습니다.
              </div>
            ) : (
              <div className="space-y-3 mb-4">
                {data.twins!.map((t, i) => (
                  <div key={i} className="rounded-2xl bg-white border border-gray-200 p-4">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-semibold text-[#0064FF]">유사도 {Math.round(t.score * 100)}%</span>
                      <span className="text-xs text-gray-400">겹친 단어: {t.shared.slice(0, 6).join(', ')}</span>
                    </div>
                    {[t.a, t.b].map((p, j) => (
                      <a
                        key={j}
                        href={p.link || undefined}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-start gap-2 py-1 group"
                      >
                        <span className="shrink-0 text-xs px-2 py-0.5 rounded bg-gray-100 text-gray-600 mt-0.5">{p.blog}</span>
                        <span className="text-sm text-gray-800 group-hover:underline">{p.title}</span>
                        {p.link && <ExternalLink className="w-3 h-3 text-gray-300 mt-1 shrink-0" />}
                      </a>
                    ))}
                  </div>
                ))}
              </div>
            )}

            {!data.unlocked && (lockedTwins > 0 || (data.shared_keywords_total ?? 0) > 5) && (
              <div className="rounded-2xl border-2 border-[#0064FF]/30 bg-[#F0F6FF] p-6 mb-8 text-center">
                <Lock className="w-6 h-6 text-[#0064FF] mx-auto mb-2" />
                <p className="font-semibold text-gray-900 mb-1">
                  {lockedTwins > 0 ? '나머지 쌍둥이 글 ' + lockedTwins.toLocaleString() + '쌍' : '전체 겹침 리포트'}
                </p>
                <p className="text-sm text-gray-600 mb-4">
                  블로그 쌍별 겹침 순위, 겹치는 키워드 전체, 언제든 다시 진단은 업체용 플랜에서 열립니다.
                </p>
                <button
                  onClick={unlock}
                  className="px-6 py-3 rounded-full bg-[#0064FF] text-white font-semibold shadow-lg shadow-[#0064FF]/20"
                >
                  전체 리포트 열기 · 월 49,900원
                </button>
              </div>
            )}

            {data.unlocked && (data.worst_pairs?.length ?? 0) > 0 && (
              <>
                <h2 className="text-lg font-semibold text-gray-900 mb-3">가장 많이 겹치는 블로그 쌍</h2>
                <div className="rounded-2xl bg-white border border-gray-200 divide-y mb-8">
                  {data.worst_pairs!.map((p) => (
                    <div key={p.pair} className="flex justify-between px-4 py-3 text-sm">
                      <span className="text-gray-800">{p.pair}</span>
                      <span className="font-semibold text-gray-900">{p.twins}쌍</span>
                    </div>
                  ))}
                </div>
              </>
            )}

            {(data.shared_keywords?.length ?? 0) > 0 && (
              <>
                <h2 className="text-lg font-semibold text-gray-900 mb-3">여러 블로그가 같이 쓰는 키워드</h2>
                <div className="flex flex-wrap gap-2 mb-8">
                  {data.shared_keywords!.map((k) => (
                    <span key={k.keyword} className="text-sm px-3 py-1.5 rounded-full bg-white border border-gray-200">
                      <b className="text-gray-900">{k.keyword}</b>
                      <span className="text-gray-500"> · 블로그 {k.blogs}개 · 글 {k.posts}개</span>
                    </span>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}
