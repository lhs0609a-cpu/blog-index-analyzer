import NearPageClient from './_NearPageClient'
import SeoContent, { type SeoBlock } from '@/components/seo/SeoContent'

const blocks: SeoBlock[] = [
  { kind: 'h2', text: '무엇을 비교하나요' },
  {
    kind: 'list',
    items: [
      '제목과 첫 문단에 키워드가 들어 있는지',
      '1페이지 글의 절반 이상이 쓰는데 내 글에는 없는 말',
      '본문 글자 수, 사진, 소제목, 동영상, 지도, 표, 발행 후 지난 날',
    ],
  },
  {
    kind: 'p',
    text: '비교 기준은 지금 그 키워드 1페이지에 있는 글입니다. 키워드마다 필요한 분량과 사진 수가 다르기 때문에 "몇 자 이상 쓰세요" 같은 고정된 기준을 쓰지 않습니다.',
  },
]

const faq = [
  {
    question: '고치면 순위가 오르나요?',
    answer:
      '보장할 수 없습니다. 순위에는 블로그의 신뢰도나 경쟁 글의 변화처럼 글 밖의 요인도 작용합니다. 고친 뒤 다시 재면 이전 순위와 나란히 볼 수 있습니다.',
  },
  {
    question: '이미 발행한 글을 고쳐도 괜찮나요?',
    answer:
      '빠진 정보를 더하거나 틀린 내용을 바로잡는 수정은 읽는 사람에게도 도움이 됩니다. 이미 1페이지에 있는 글은 꼭 필요한 부분만 고치세요.',
  },
  {
    question: '아직 발행하지 않은 글도 비교할 수 있나요?',
    answer: '발행 전 원고는 원고 점검에서 확인하세요. 이 화면은 발행한 글의 실제 순위를 기준으로 비교합니다.',
  },
]

export default function NearPage() {
  return (
    <>
      <NearPageClient />
      <SeoContent
        blocks={blocks}
        faq={faq}
        links={[
          { href: '/draft-check', label: '발행 전 원고 점검' },
          { href: '/keyword-recommend', label: '내 블로그 맞춤 키워드 추천' },
        ]}
      />
    </>
  )
}
