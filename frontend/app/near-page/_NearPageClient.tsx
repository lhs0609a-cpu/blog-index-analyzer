'use client'

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { useAuthStore } from '@/lib/stores/auth'
import { errorMessage } from '@/lib/api/errors'
import {
  getNearJob,
  getNearOverview,
  startNearCompare,
  startNearScan,
  type CompareJob,
  type NearUsage,
  type RankState,
  type ScanJob,
} from '@/lib/api/nearPage'
import CompareView, { rankText } from './_CompareView'

const GROUPS: { title: string; help?: string; states: RankState[] }[] = [
  { title: '조금만 고치면 1페이지', help: '11~20위에 있는 글입니다. 여기부터 고치세요.', states: ['near'] },
  { title: '이미 1페이지', states: ['page1'] },
  { title: '20위 밖', help: '고칠 점은 볼 수 있지만, 수정만으로 1페이지까지 가기는 더 어렵습니다.', states: ['far', 'out'] },
  { title: '확인하지 못한 키워드', help: '검색 결과를 읽지 못했습니다. 순위가 없다는 뜻이 아닙니다.', states: ['unknown'] },
]

const busy = (job: { status: string } | null | undefined) => job?.status === 'queued' || job?.status === 'running'

export default function NearPageClient() {
  const { isAuthenticated } = useAuthStore()
  const [ready, setReady] = useState(false)
  const [blog, setBlog] = useState('')
  const [scan, setScan] = useState<ScanJob | null>(null)
  const [compares, setCompares] = useState<CompareJob[]>([])
  const [usage, setUsage] = useState<NearUsage | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [keyword, setKeyword] = useState('')
  const [starting, setStarting] = useState(false)

  // 방문자 급락 진단에서 넘어오면 비교할 키워드를 채워 둔다
  useEffect(() => {
    const q = new URLSearchParams(window.location.search)
    const kw = q.get('keyword')?.slice(0, 50)
    if (!kw) return
    setBlog(q.get('blog') ?? '')
    setKeyword(kw)
  }, [])

  useEffect(() => {
    if (!isAuthenticated) {
      setReady(true)
      return
    }
    getNearOverview()
      .then((o) => {
        setScan(o.scan)
        setCompares(o.compares)
        setUsage(o.usage)
        const last = o.scan?.blog_id ?? o.compares[0]?.blog_id
        if (last) setBlog((b) => b || last)
        const running = o.compares.find(busy)
        if (running) setOpen(running.keyword)
      })
      .catch((e) => toast.error(errorMessage(e, '이전 결과를 불러오지 못했습니다')))
      .finally(() => setReady(true))
  }, [isAuthenticated])

  const putCompare = useCallback(
    (job: CompareJob) => setCompares((list) => [job, ...list.filter((c) => c.keyword !== job.keyword || c.blog_id !== job.blog_id)]),
    []
  )

  const running = [busy(scan) ? scan!.id : null, ...compares.filter(busy).map((c) => c.id)].filter(Boolean).join(',')
  useEffect(() => {
    if (!running) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      for (const id of running.split(',')) {
        try {
          const { usage: u, ...job } = await getNearJob(id)
          if (stopped) return
          setUsage(u)
          if (job.kind === 'scan') setScan(job as ScanJob)
          else putCompare(job as CompareJob)
        } catch {
          // 잠깐의 통신 실패는 다음 회차에 다시 묻는다
        }
      }
      if (!stopped) timer = setTimeout(tick, 3000)
    }
    timer = setTimeout(tick, 1500)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [running, putCompare])

  const start = async (run: () => Promise<void>) => {
    if (starting) return
    setStarting(true)
    try {
      await run()
    } catch (e) {
      toast.error(errorMessage(e, '시작하지 못했습니다. 잠시 후 다시 시도해주세요.'))
    } finally {
      setStarting(false)
    }
  }

  const compare = (blogId: string, kw: string) =>
    start(async () => {
      const job = await startNearCompare(blogId, kw)
      putCompare(job)
      setOpen(job.keyword)
    })

  const items = scan?.result?.items ?? []
  const comparing = compares.some(busy)
  const compareOf = (blogId: string, kw: string) => compares.find((c) => c.keyword === kw && c.blog_id === blogId)
  const extra = compares.filter((c) => !(c.blog_id === scan?.blog_id && items.some((i) => i.keyword === c.keyword)))
  const scanLeft = usage ? Math.max(0, usage.scan.limit - usage.scan.used) : null
  const compareLeft = usage ? Math.max(0, usage.compare.limit - usage.compare.used) : null
  const nearCount = items.filter((i) => i.state === 'near').length

  const panel = (blogId: string, kw: string, quiet = false) => {
    const job = compareOf(blogId, kw)
    const isOpen = open === kw
    return (
      <>
        <div className="flex flex-wrap gap-2 mt-3">
          {job?.status === 'done' && (
            <button
              onClick={() => setOpen(isOpen ? null : kw)}
              aria-expanded={isOpen}
              className="px-4 py-2 rounded-lg border border-gray-300 text-sm font-medium text-gray-800"
            >
              {isOpen ? '접기' : '비교 결과 보기'}
            </button>
          )}
          <button
            onClick={() => compare(blogId, kw)}
            disabled={starting || comparing || compareLeft === 0}
            className={`px-4 py-2 rounded-lg border text-sm font-bold disabled:opacity-50 inline-flex items-center gap-1.5 ${
              quiet ? 'border-gray-300 text-gray-800' : 'border-[#0064FF] bg-[#0064FF] text-white'
            }`}
          >
            {busy(job) && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            {busy(job) ? '상위 글과 비교하는 중…' : job?.status === 'done' ? '다시 재기' : '고칠 점 보기'}
          </button>
        </div>
        {job?.status === 'failed' && <p className="text-sm text-red-600 mt-2">{job.error}</p>}
        {isOpen && job?.result && (
          <div className="mt-4 rounded-xl bg-gray-50 p-4 sm:p-5">
            <CompareView job={job} />
          </div>
        )}
      </>
    )
  }

  return (
    <div className="bg-gradient-to-b from-[#F5F7FA] to-white">
      <div className="max-w-3xl mx-auto px-4 pt-28 pb-12">
        <h1 className="text-3xl font-bold text-gray-900 mb-2">조금만 고치면 1페이지</h1>
        <p className="text-gray-600 mb-6">
          11~20위에 걸려 있는 내 글을 찾고, 1페이지 글과 무엇이 다른지 비교해 고칠 점을 알려 줍니다.
        </p>

        {!ready ? (
          <Loader2 className="w-5 h-5 animate-spin text-gray-400" aria-label="불러오는 중" />
        ) : !isAuthenticated ? (
          <div className="bg-white rounded-2xl border border-gray-200 p-6 text-center">
            <p className="text-gray-700 mb-4">무료 회원도 하루에 키워드 3개의 순위 확인과 글 비교 1회를 쓸 수 있습니다.</p>
            <Link
              href="/login?next=/near-page"
              className="inline-block px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold"
            >
              로그인하고 내 글 찾기
            </Link>
          </div>
        ) : (
          <>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (blog.trim()) start(async () => setScan(await startNearScan(blog.trim())))
              }}
              className="flex flex-col sm:flex-row gap-2"
            >
              <input
                value={blog}
                onChange={(e) => setBlog(e.target.value)}
                aria-label="블로그 주소 또는 아이디"
                placeholder="블로그 주소 또는 아이디"
                className="flex-1 px-4 py-3 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
              />
              <button
                disabled={starting || busy(scan) || !blog.trim() || scanLeft === 0}
                className="px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold disabled:opacity-50"
              >
                {busy(scan) ? '순위 재는 중…' : '내 글 찾기'}
              </button>
            </form>
            {usage && (
              <p className="text-sm text-gray-500 mt-2 mb-8">
                한 번에 키워드 {usage.keywords}개 · 오늘 남은 횟수: 찾기 {scanLeft}회, 비교 {compareLeft}회
                {(scanLeft === 0 || compareLeft === 0) && (
                  <>
                    {' '}
                    ·{' '}
                    <Link href="/pricing" className="text-[#0064FF] font-medium">
                      한도 늘리기
                    </Link>
                  </>
                )}
              </p>
            )}

            <div aria-live="polite">
              {scan?.status === 'failed' && <p className="text-red-600 mb-6">{scan.error}</p>}
              {busy(scan) && (
                <p className="text-sm text-gray-600 mb-4 inline-flex items-center gap-2">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  {scan?.result
                    ? `${scan.result.total}개 중 ${items.length}개 확인했습니다. 화면을 닫아도 계속 진행됩니다.`
                    : '최근 글에서 키워드를 고르고 있습니다. 몇 분 걸릴 수 있습니다.'}
                </p>
              )}
              {scan?.status === 'done' && (
                <p className="text-sm text-gray-700 mb-4">
                  <b>{scan.blog_id}</b> 키워드 {items.length}개 확인.{' '}
                  {nearCount > 0
                    ? `1페이지에 가까운 글이 ${nearCount}개 있습니다.`
                    : '이번에 잰 키워드 중 11~20위 글은 없었습니다. 노리는 키워드가 있다면 아래에 직접 넣어 보세요.'}
                </p>
              )}
            </div>

            {GROUPS.map((g) => {
              const rows = items
                .filter((i) => g.states.includes(i.state))
                .sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99))
              if (!rows.length || !scan) return null
              return (
                <section key={g.title} className="mb-6 bg-white rounded-2xl border border-gray-200">
                  <div className="px-5 py-4 border-b border-gray-100">
                    <h2 className="font-bold text-gray-900">{g.title}</h2>
                    {g.help && <p className="text-sm text-gray-500 mt-0.5">{g.help}</p>}
                  </div>
                  <ul className="divide-y divide-gray-100">
                    {rows.map((i) => (
                      <li key={i.keyword} className="p-5">
                        <div className="flex items-baseline gap-3">
                          <span className="font-bold text-gray-900 flex-1 min-w-0 break-words">{i.keyword}</span>
                          <span className="font-bold text-[#0064FF] whitespace-nowrap">{rankText(i.rank, i.state)}</span>
                        </div>
                        <p className="text-sm text-gray-500 mt-1 break-words">
                          {i.volume != null && `월 검색 ${i.volume.toLocaleString()}회 · `}
                          {i.post_url ? (
                            <a href={i.post_url} target="_blank" rel="noreferrer" className="hover:text-[#0064FF]">
                              {i.post_title}
                            </a>
                          ) : (
                            i.post_title
                          )}
                        </p>
                        {panel(scan.blog_id, i.keyword, i.state !== 'near')}
                      </li>
                    ))}
                  </ul>
                </section>
              )
            })}

            <section className="bg-white rounded-2xl border border-gray-200 p-5">
              <h2 className="font-bold text-gray-900">키워드를 직접 넣어 비교하기</h2>
              <p className="text-sm text-gray-500 mt-0.5 mb-3">
                오래된 글이나 목록에 없는 키워드도 비교할 수 있습니다. 위에 적은 블로그 기준입니다.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  if (blog.trim() && keyword.trim()) compare(blog.trim(), keyword.trim())
                }}
                className="flex flex-col sm:flex-row gap-2"
              >
                <input
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  maxLength={50}
                  aria-label="비교할 키워드"
                  placeholder="예: 전세보증보험 가입조건"
                  className="flex-1 px-4 py-2.5 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
                />
                <button
                  disabled={starting || comparing || !blog.trim() || !keyword.trim() || compareLeft === 0}
                  className="px-5 py-2.5 rounded-xl border border-[#0064FF] text-[#0064FF] font-bold disabled:opacity-50"
                >
                  비교하기
                </button>
              </form>
              {extra.length > 0 && (
                <ul className="mt-4 divide-y divide-gray-100 border-t border-gray-100">
                  {extra.map((c) => (
                    <li key={c.id} className="py-4">
                      <div className="flex items-baseline gap-3">
                        <span className="font-bold text-gray-900 flex-1 min-w-0 break-words">
                          {c.keyword}
                          {c.blog_id !== scan?.blog_id && (
                            <span className="ml-2 text-sm font-normal text-gray-500">{c.blog_id}</span>
                          )}
                        </span>
                        {c.result && (
                          <span className="font-bold text-[#0064FF] whitespace-nowrap">
                            {rankText(c.result.rank, c.result.state)}
                          </span>
                        )}
                      </div>
                      {panel(c.blog_id, c.keyword)}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  )
}
