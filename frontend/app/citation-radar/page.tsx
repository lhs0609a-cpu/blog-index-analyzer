import CitationRadarClient from './_CitationRadarClient'
import SeoContent, { type SeoBlock } from '@/components/seo/SeoContent'

const blocks: SeoBlock[] = [
  { kind: 'h2', text: 'AI 인용을 어떻게 확인하나요' },
  {
    kind: 'p',
    text: '네이버 검색 결과의 AI 브리핑에는 답변을 만들 때 참고한 출처 목록이 붙습니다. 최근 글 제목에서 키워드를 뽑아 실제로 검색하고, 그 출처 목록에 내 블로그가 있는지 확인합니다. 점수나 추정이 아니라 그 시점에 관측한 결과입니다.',
  },
  {
    kind: 'table',
    headers: ['표시', '의미'],
    rows: [
      ['인용됨', 'AI 브리핑 출처에 내 블로그 글이 있습니다'],
      ['인용 안 됨', 'AI 브리핑은 있지만 출처에 내 글이 없습니다'],
      ['AI 답변 없음', '이 키워드에는 AI 브리핑이 나오지 않았습니다. 인용 실패가 아닙니다'],
      ['확인 실패', '검색 결과를 읽지 못했습니다. 인용 여부를 판단하지 않습니다'],
    ],
  },
]

const faq = [
  {
    question: '한 번 인용되면 계속 유지되나요?',
    answer:
      '아닙니다. 같은 키워드에서도 시점에 따라 출처가 바뀝니다. 그래서 자동 확인은 연속 두 번 같은 결과가 나왔을 때만 변화로 보고 알립니다.',
  },
  {
    question: '인용이 빠진 이유도 알 수 있나요?',
    answer:
      '이유는 네이버가 공개하지 않아 단정할 수 없습니다. 대신 지금 어떤 글이 출처로 쓰이는지 보여 드리므로 내 글과 직접 비교할 수 있습니다.',
  },
  {
    question: '네이버가 보여주는 인용 수와 같은가요?',
    answer:
      '다릅니다. 이 화면은 확인한 키워드에서 인용됐는지를 보는 것이고, 네이버가 집계하는 전체 인용 횟수가 아닙니다.',
  },
]

export default function CitationRadarPage() {
  return (
    <>
      <CitationRadarClient />
      <SeoContent
        blocks={blocks}
        faq={faq}
        links={[
          { href: '/keyword-recommend', label: '내 블로그에 맞는 키워드 추천' },
          { href: '/keyword-check', label: '키워드 상위노출 판정' },
        ]}
      />
    </>
  )
}
