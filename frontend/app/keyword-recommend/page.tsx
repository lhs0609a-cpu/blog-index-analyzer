import KeywordRecommendClient from './_KeywordRecommendClient'
import SeoContent, { type SeoBlock } from '@/components/seo/SeoContent'

const blocks: SeoBlock[] = [
  { kind: 'h2', text: '어떻게 고르나요' },
  {
    kind: 'list',
    items: [
      '최근 글 제목에서 내가 이미 다루고 있는 주제를 찾습니다',
      '그 주제와 관련된 키워드 중 월 검색량이 100회 이상인 것을 고릅니다',
      '키워드마다 실제 블로그탭 1페이지를 가져와, 그 자리의 블로그들과 내 블로그를 같은 기준으로 비교합니다',
    ],
  },
  {
    kind: 'p',
    text: '검색량과 경쟁 문서 수만으로 추천하지 않습니다. 같은 검색량이라도 1페이지에 어떤 블로그가 있느냐에 따라 난이도가 전혀 다르기 때문입니다.',
  },
]

const faq = [
  {
    question: '추천된 키워드로 쓰면 상위노출이 보장되나요?',
    answer:
      '아닙니다. 지금 1페이지에 있는 블로그들과 비교한 예측입니다. 글의 내용과 네이버의 순위 변화에 따라 결과가 달라집니다.',
  },
  {
    question: '왜 몇 분씩 걸리나요?',
    answer:
      '키워드마다 1페이지 블로그들을 하나씩 채점하기 때문입니다. 끝난 키워드부터 바로 표시되고, 화면을 닫았다가 1시간 안에 돌아와도 이어서 볼 수 있습니다.',
  },
]

export default function KeywordRecommendPage() {
  return (
    <>
      <KeywordRecommendClient />
      <SeoContent
        blocks={blocks}
        faq={faq}
        links={[
          { href: '/keyword-check', label: '키워드 하나만 직접 판정하기' },
          { href: '/citation-radar', label: 'AI 인용 레이더' },
        ]}
      />
    </>
  )
}
