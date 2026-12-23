import { pageMetadata } from '@/lib/seo'

export const metadata = pageMetadata({
  title: '블로그 키워드 추천 - 내 블로그로 노려볼 만한 키워드 찾기',
  description:
    '블로그 주소만 넣으면 최근 글 주제에서 검색 수요가 있는 키워드를 고르고, 실제 1페이지 블로그들과 내 블로그를 비교해 노려볼 만한 키워드를 알려 줍니다.',
  path: '/keyword-recommend',
  keywords: ['블로그 키워드 추천', '블로그 키워드 찾기', '상위노출 키워드', '블로그 글감 추천'],
})

export default function KeywordRecommendLayout({ children }: { children: React.ReactNode }) {
  return children
}
