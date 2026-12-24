'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { Check, Loader2 } from 'lucide-react'
import toast from 'react-hot-toast'
import { useAuthStore } from '@/lib/stores/auth'
import { errorMessage } from '@/lib/api/errors'
import { getDropJob, getDropOverview, startDrop, type DropJob, type DropUsage, type Span } from '@/lib/api/visitDrop'
import DropResult from './_DropResult'

const SPANS: { value: Span; label: string }[] = [
  { value: 7, label: '최근 1주' },
  { value: 30, label: '한 달쯤 전' },
  { value: 90, label: '석 달쯤 전' },
]

const STEPS = [
  ['visitors', '방문자 수'],
  ['rank', '검색 순위'],
  ['index', '글이 검색에 나오는지'],
  ['demand', '키워드 검색량'],
  ['posting', '새 글 수'],
  ['market', '다른 블로그 추세'],
] as const

const busy = (job: DropJob | null) => job?.status === 'queued' || job?.status === 'running'

const when = (iso: string) =>
  new Date(iso).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export default function VisitDropClient() {
  const { isAuthenticated } = useAuthStore()
  const [ready, setReady] = useState(false)
  const [blog, setBlog] = useState('')
  const [span, setSpan] = useState<Span>(7)
  const [usual, setUsual] = useState('')
  const [jobs, setJobs] = useState<DropJob[]>([])
  const [shown, setShown] = useState<string | null>(null)
  const [usage, setUsage] = useState<DropUsage | null>(null)
  const [starting, setStarting] = useState(false)

  useEffect(() => {
    if (!isAuthenticated) {
      setReady(true)
      return
    }
    getDropOverview()
      .then((o) => {
        setJobs(o.jobs)
        setUsage(o.usage)
        if (o.jobs[0]) {
          setShown(o.jobs[0].id)
          setBlog((b) => b || o.jobs[0].blog_id)
        }
      })
      .catch((e) => toast.error(errorMessage(e, '이전 진단을 불러오지 못했습니다')))
      .finally(() => setReady(true))
  }, [isAuthenticated])

  const put = (job: DropJob) =>
    setJobs((list) => (list.some((j) => j.id === job.id) ? list.map((j) => (j.id === job.id ? job : j)) : [job, ...list]))

  const running = jobs.find(busy)?.id
  useEffect(() => {
    if (!running) return
    let stopped = false
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      try {
        const { usage: u, ...job } = await getDropJob(running)
        if (stopped) return
        setUsage(u)
        put(job)
      } catch {
        // 잠깐의 통신 실패는 다음 회차에 다시 묻는다
      }
      if (!stopped) timer = setTimeout(tick, 2500)
    }
    timer = setTimeout(tick, 1500)
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [running])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (starting || !blog.trim()) return
    setStarting(true)
    try {
      const job = await startDrop(blog.trim(), span, Number(usual) || null)
      put(job)
      setShown(job.id)
    } catch (err) {
      toast.error(errorMessage(err, '시작하지 못했습니다. 잠시 후 다시 시도해주세요.'))
    } finally {
      setStarting(false)
    }
  }

  const left = usage ? Math.max(0, usage.limit - usage.used) : null
  const job = jobs.find((j) => j.id === shown) ?? null
  const steps = job?.result?.steps ?? []

  return (
    <div className="bg-gradient-to-b from-[#F5F7FA] to-white">
      <div className="max-w-3xl mx-auto px-4 pt-28 pb-12">
        <h1 className="text-3xl font-bold text-gray-900 mb-2">방문자가 왜 줄었을까</h1>
        <p className="text-gray-600 mb-6">
          검색 순위, 검색 노출, 키워드 검색량, 발행 수, 다른 블로그의 추세를 각각 확인해 의심되는 원인과 할 일을 알려 줍니다.
        </p>

        {!ready ? (
          <Loader2 className="w-5 h-5 animate-spin text-gray-400" aria-label="불러오는 중" />
        ) : !isAuthenticated ? (
          <div className="bg-white rounded-2xl border border-gray-200 p-6 text-center">
            <p className="text-gray-700 mb-4">무료 회원도 하루 1번 진단할 수 있습니다.</p>
            <Link
              href="/login?next=/visit-drop"
              className="inline-block px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold"
            >
              로그인하고 진단하기
            </Link>
          </div>
        ) : (
          <>
            <form onSubmit={submit} className="bg-white rounded-2xl border border-gray-200 p-5 space-y-4">
              <label className="block">
                <span className="text-sm font-medium text-gray-800">블로그 주소 또는 아이디</span>
                <input
                  value={blog}
                  onChange={(e) => setBlog(e.target.value)}
                  className="mt-1 w-full px-4 py-3 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
                />
              </label>
              <fieldset>
                <legend className="text-sm font-medium text-gray-800 mb-1">언제부터 줄었나요?</legend>
                <div className="flex flex-wrap gap-2">
                  {SPANS.map((s) => (
                    <label
                      key={s.value}
                      className={`px-4 py-2 rounded-lg border text-sm font-medium cursor-pointer focus-within:ring-2 focus-within:ring-[#0064FF] ${
                        span === s.value ? 'border-[#0064FF] bg-blue-50 text-[#0064FF]' : 'border-gray-300 text-gray-800'
                      }`}
                    >
                      <input
                        type="radio"
                        name="span"
                        checked={span === s.value}
                        onChange={() => setSpan(s.value)}
                        className="sr-only"
                      />
                      {s.label}
                    </label>
                  ))}
                </div>
              </fieldset>
              <label className="block">
                <span className="text-sm font-medium text-gray-800">줄기 전 하루 방문자 수 (선택)</span>
                <input
                  value={usual}
                  onChange={(e) => setUsual(e.target.value.replace(/\D/g, '').slice(0, 8))}
                  inputMode="numeric"
                  placeholder="예: 500"
                  className="mt-1 w-full sm:w-48 block px-4 py-2.5 rounded-xl border border-gray-300 focus:border-[#0064FF] outline-none"
                />
                <span className="block text-sm text-gray-500 mt-1">
                  네이버는 최근 5일 방문자만 공개합니다. 비워 두면 블스피에 쌓인 기록과 비교합니다.
                </span>
              </label>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  disabled={starting || !!running || !blog.trim() || left === 0}
                  className="px-6 py-3 rounded-xl bg-[#0064FF] text-white font-bold disabled:opacity-50"
                >
                  {running ? '진단하는 중…' : '원인 진단하기'}
                </button>
                {left !== null && (
                  <span className="text-sm text-gray-500">
                    오늘 {left}회 남음
                    {left === 0 && (
                      <>
                        {' '}
                        ·{' '}
                        <Link href="/pricing" className="text-[#0064FF] font-medium">
                          한도 늘리기
                        </Link>
                      </>
                    )}
                  </span>
                )}
              </div>
            </form>

            <div className="mt-6" aria-live="polite">
              {job?.status === 'failed' && <p className="text-red-600">{job.error}</p>}
              {busy(job) && (
                <div className="bg-white rounded-2xl border border-gray-200 p-5">
                  <p className="text-sm text-gray-600 mb-3">1~3분 걸립니다. 화면을 닫아도 계속 진행됩니다.</p>
                  <ul className="space-y-2 text-sm">
                    {STEPS.map(([key, label]) => (
                      <li key={key} className="flex items-center gap-2 text-gray-800">
                        {steps.includes(key) ? (
                          <Check className="w-4 h-4 text-green-600" aria-label="끝남" />
                        ) : (
                          <Loader2 className="w-4 h-4 animate-spin text-gray-400" aria-label="확인 중" />
                        )}
                        {label}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {job?.status === 'done' && <DropResult job={job} />}
            </div>

            {jobs.length > 1 && (
              <section className="mt-8">
                <h2 className="font-bold text-gray-900 mb-2">지난 진단</h2>
                <ul className="bg-white rounded-2xl border border-gray-200 divide-y divide-gray-100">
                  {jobs.map((j) => (
                    <li key={j.id}>
                      <button
                        onClick={() => setShown(j.id)}
                        aria-current={j.id === shown}
                        className={`w-full text-left px-5 py-3 text-sm ${j.id === shown ? 'bg-blue-50' : 'hover:bg-gray-50'}`}
                      >
                        <span className="text-gray-500">
                          {when(j.created_at)} · {j.blog_id}
                        </span>
                        <span className="block text-gray-900 font-medium break-words">
                          {j.status === 'failed' ? j.error : j.result?.headline ?? '진단하는 중'}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </div>
  )
}
