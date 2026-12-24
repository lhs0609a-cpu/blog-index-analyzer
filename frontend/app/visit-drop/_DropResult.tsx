import Link from 'next/link'
import type { CauseLevel, DropCause, DropJob, DropVisitors } from '@/lib/api/visitDrop'

const LEVEL: Record<CauseLevel, { label: string; className: string }> = {
  strong: { label: '유력', className: 'bg-red-50 text-red-700' },
  possible: { label: '의심', className: 'bg-amber-50 text-amber-800' },
  clear: { label: '이상 없음', className: 'bg-green-50 text-green-700' },
  unknown: { label: '확인 못 함', className: 'bg-gray-100 text-gray-600' },
}

const SOURCE = {
  daily: '블스피가 매일 기록한 값',
  snapshot: '블스피에서 분석했을 때 잰 값',
  input: '직접 넣은 값',
}

const day = (iso: string) => {
  const [, m, d] = iso.split('-')
  return `${Number(m)}월 ${Number(d)}일`
}

const href = (c: DropCause, blogId: string) =>
  c.link!.keyword
    ? `${c.link!.href}?blog=${encodeURIComponent(blogId)}&keyword=${encodeURIComponent(c.link!.keyword)}`
    : c.link!.href

function Visitors({ v }: { v: DropVisitors }) {
  if (v.now === null)
    return (
      <p className="text-sm text-gray-600">
        이 블로그의 방문자 수를 읽지 못했습니다. 방문자 수를 공개하지 않는 블로그일 수 있습니다.
      </p>
    )
  return (
    <div>
      <p className="text-gray-900 text-lg">
        하루 방문자{' '}
        {v.before !== null && (
          <>
            <b>{v.before.toLocaleString()}명</b> →{' '}
          </>
        )}
        <b>{v.now.toLocaleString()}명</b>
        {v.change !== null && (
          <span className={`ml-2 font-bold ${v.change < 0 ? 'text-red-600' : 'text-green-700'}`}>
            {v.change > 0 ? '+' : ''}
            {v.change}%
          </span>
        )}
      </p>
      <p className="text-sm text-gray-500 mt-1">
        지금 값은 최근 {v.now_days}일 평균입니다(오늘 제외).{' '}
        {v.source
          ? `평소 값은 ${SOURCE[v.source]}입니다.`
          : '평소 방문자 기록이 없어 얼마나 줄었는지는 재지 못했습니다. 평소 방문자 수를 넣고 다시 진단하거나, 오늘부터 쌓이는 기록으로 다음에 비교하세요.'}
      </p>
    </div>
  )
}

export default function DropResult({ job }: { job: DropJob }) {
  const r = job.result
  if (!r?.visitors || !r.causes) return null
  const found = r.causes.filter((c) => c.level === 'strong' || c.level === 'possible')
  const rest = r.causes.filter((c) => c.level === 'clear' || c.level === 'unknown')

  const card = (c: DropCause) => (
    <li key={c.key} className="p-5">
      <div className="flex items-center gap-2">
        <h3 className="font-bold text-gray-900">{c.title}</h3>
        <span className={`text-xs font-bold px-2 py-0.5 rounded-full whitespace-nowrap ${LEVEL[c.level].className}`}>
          {LEVEL[c.level].label}
        </span>
      </div>
      <p className="text-sm text-gray-700 mt-1 break-words">{c.summary}</p>
      {c.evidence.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm list-disc pl-5 text-gray-600">
          {c.evidence.map((e, i) => (
            <li key={i} className="break-words">
              {e.url ? (
                <a href={e.url} target="_blank" rel="noreferrer" className="hover:text-[#0064FF]">
                  {e.text}
                </a>
              ) : (
                e.text
              )}
            </li>
          ))}
        </ul>
      )}
      {c.todo && (
        <p className="text-sm text-gray-900 mt-3 break-words">
          <b>할 일</b> {c.todo}
        </p>
      )}
      {c.link && (
        <Link
          href={href(c, job.blog_id)}
          className="inline-block mt-3 px-4 py-2 rounded-lg border border-[#0064FF] text-[#0064FF] text-sm font-bold break-words"
        >
          {c.link.label}
        </Link>
      )}
    </li>
  )

  return (
    <div className="space-y-6">
      <section className="bg-white rounded-2xl border border-gray-200 p-5 space-y-4">
        <div>
          <p className="text-sm text-gray-500">{job.blog_id}</p>
          <h2 className="text-xl font-bold text-gray-900 mt-0.5 break-words">{r.headline}</h2>
          {r.body && <p className="text-sm text-gray-700 mt-1">{r.body}</p>}
        </div>
        <Visitors v={r.visitors} />
        {r.period && (
          <p className="text-xs text-gray-500">
            비교 기간: 지금 {day(r.period.now_from)}~{day(r.period.now_to)}, 줄기 전 {day(r.period.before_from)}~
            {day(r.period.before_to)}
          </p>
        )}
      </section>

      {found.length > 0 && (
        <section className="bg-white rounded-2xl border border-gray-200">
          <h2 className="font-bold text-gray-900 px-5 py-4 border-b border-gray-100">살펴볼 원인</h2>
          <ul className="divide-y divide-gray-100">{found.map(card)}</ul>
        </section>
      )}
      {rest.length > 0 && (
        <section className="bg-white rounded-2xl border border-gray-200">
          <h2 className="font-bold text-gray-900 px-5 py-4 border-b border-gray-100">그 밖에 확인한 것</h2>
          <ul className="divide-y divide-gray-100">{rest.map(card)}</ul>
        </section>
      )}
      <p className="text-xs text-gray-500">
        밖에서 관측할 수 있는 것만 확인한 결과이며, 원인을 확정하지는 않습니다. 홈피드나 이웃, 외부 링크로 온 방문은 네이버
        블로그 통계에서 확인하세요.
      </p>
    </div>
  )
}
