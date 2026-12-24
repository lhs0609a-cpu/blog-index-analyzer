import type { CompareJob, RankState } from '@/lib/api/nearPage'

export const rankText = (rank: number | null, state: RankState) =>
  rank ? `${rank}위` : state === 'unknown' ? '확인 못 함' : '30위 밖'

const day = (iso: string) => new Date(iso).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })

export default function CompareView({ job }: { job: CompareJob }) {
  const r = job.result
  if (!r) return null
  const p = r.previous
  return (
    <div className="space-y-6">
      <div>
        <p className="text-gray-900">
          지금 <b>{rankText(r.rank, r.state)}</b>
          {p && (
            <span className="text-gray-600">
              {' '}
              · {day(p.at)}에는 {rankText(p.rank, p.state)}
              {p.edited === true && ', 그 뒤 글을 고쳤습니다'}
              {p.edited === false && ', 그 뒤 글은 그대로입니다'}
            </span>
          )}
        </p>
        <a href={r.mine.url} target="_blank" rel="noreferrer" className="text-sm text-[#0064FF] break-words">
          {r.mine.title}
        </a>
      </div>

      <section>
        <h3 className="font-bold text-gray-900 mb-3">이렇게 고치세요</h3>
        {r.actions.length > 0 ? (
          <ol className="space-y-4">
            {r.actions.map((a, i) => (
              <li key={a.field} className="flex gap-3">
                <span className="w-6 h-6 shrink-0 rounded-full bg-[#0064FF] text-white text-xs font-bold flex items-center justify-center">
                  {i + 1}
                </span>
                <div className="min-w-0">
                  <p className="font-semibold text-gray-900">{a.title}</p>
                  <p className="text-sm text-gray-600 mt-0.5 break-words">{a.why}</p>
                  <p className="text-sm text-gray-800 mt-1 break-words">{a.how}</p>
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-gray-700">
            글 구성에서는 1페이지 글과 뚜렷한 차이가 없습니다. 이 글을 더 고치기보다 다른 글을 살펴보세요.
          </p>
        )}
      </section>

      {r.topics.length > 0 && (
        <section>
          <h3 className="font-bold text-gray-900 mb-3">상위 글에는 있고 내 글에는 없는 말</h3>
          <ul className="space-y-2 text-sm">
            {r.topics.map((t) => (
              <li key={t.term} className="break-words">
                <b className="text-gray-900">{t.term}</b>{' '}
                <span className="text-gray-500">
                  {r.tops.length}개 중 {t.used}개 글
                </span>
                {t.example && (
                  <a
                    href={t.example.url}
                    target="_blank"
                    rel="noreferrer"
                    className="block text-gray-600 hover:text-[#0064FF]"
                  >
                    예: “{t.example.text}”
                  </a>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3 className="font-bold text-gray-900 mb-3">숫자로 비교</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-gray-500 border-b border-gray-200">
                <th className="py-2 pr-3 font-medium">항목</th>
                <th className="py-2 pr-3 font-medium text-right">내 글</th>
                <th className="py-2 pr-3 font-medium text-right">상위 글 가운데값</th>
                <th className="py-2 font-medium text-right">상위 글 범위</th>
              </tr>
            </thead>
            <tbody>
              {r.metrics.map((m) => (
                <tr key={m.field} className="border-b border-gray-100 text-gray-800">
                  <td className="py-2 pr-3">{m.label}</td>
                  <td className="py-2 pr-3 text-right font-semibold whitespace-nowrap">
                    {m.mine.toLocaleString()}
                    {m.unit}
                  </td>
                  <td className="py-2 pr-3 text-right whitespace-nowrap">
                    {m.median.toLocaleString()}
                    {m.unit}
                  </td>
                  <td className="py-2 text-right text-gray-500 whitespace-nowrap">
                    {m.min.toLocaleString()}~{m.max.toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <details>
        <summary className="font-bold text-gray-900 cursor-pointer">비교한 상위 글 {r.tops.length}개와 소제목</summary>
        <ul className="mt-3 space-y-3 text-sm">
          {r.tops.map((t) => (
            <li key={t.url}>
              <a href={t.url} target="_blank" rel="noreferrer" className="font-medium text-[#0064FF] break-words">
                {t.rank}위 · {t.title}
              </a>
              {t.headings.length > 0 && (
                <p className="text-gray-600 mt-0.5 break-words">{t.headings.join(' / ')}</p>
              )}
            </li>
          ))}
        </ul>
      </details>

      <p className="text-xs text-gray-500">
        1페이지 글과의 차이를 잰 결과이며, 고치면 순위가 오른다는 보장은 아닙니다. 고친 뒤 며칠 지나 다시 재 보세요.
      </p>
    </div>
  )
}
