import VisitDropClient from './_VisitDropClient'
import SeoContent, { type SeoBlock } from '@/components/seo/SeoContent'

const blocks: SeoBlock[] = [
  { kind: 'h2', text: '무엇을 확인하나요' },
  {
    kind: 'list',
    items: [
      '검색 순위: 전에 잰 순위보다 내려간 키워드가 있는지',
      '검색 노출: 전에 나오던 글이 제목 검색에서 사라졌는지',
      '검색량: 내 글 키워드를 찾는 사람이 줄었는지, 작년 이맘때도 줄었는지',
      '발행 수: 새 글이 평소보다 줄었는지',
      '다른 블로그: 같은 기간에 다른 블로그 방문자도 함께 줄었는지',
    ],
  },
  {
    kind: 'p',
    text: '근거가 있는 것만 원인으로 표시합니다. 비교할 기록이 없거나 읽지 못한 항목은 "이상 없음"이 아니라 "확인 못 함"으로 따로 보여 줍니다.',
  },
]

const faq = [
  {
    question: '처음 쓰는데 순위 하락이 왜 "확인 못 함"인가요?',
    answer:
      '순위가 내려갔는지 알려면 전에 잰 순위가 있어야 합니다. 첫 진단에서 지금 순위를 저장하므로 다음 진단부터 비교할 수 있습니다. 순위 추적을 쓰고 있다면 그 기록도 함께 봅니다.',
  },
  {
    question: '저품질 블로그인지 알 수 있나요?',
    answer:
      '네이버는 저품질이라는 판정을 공개하지 않습니다. 이 진단은 글 제목을 실제로 검색해 나오는지 관측할 뿐, 네이버 내부 판정을 알려 주지는 않습니다.',
  },
  {
    question: '원인을 못 찾았다고 나오면 어떻게 하나요?',
    answer:
      '네이버 블로그 통계의 유입분석에서 줄어든 경로를 보세요. 홈피드, 이웃, 외부 링크로 온 방문은 블로그 주인만 볼 수 있어 이 진단으로는 확인할 수 없습니다.',
  },
]

export default function VisitDropPage() {
  return (
    <>
      <VisitDropClient />
      <SeoContent
        blocks={blocks}
        faq={faq}
        links={[
          { href: '/near-page', label: '상위 글과 내 글 비교' },
          { href: '/blog-check', label: '블로그 검색 노출 진단' },
        ]}
      />
    </>
  )
}
