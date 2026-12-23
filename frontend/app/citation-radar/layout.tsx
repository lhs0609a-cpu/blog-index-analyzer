import { pageMetadata } from '@/lib/seo'

export const metadata = pageMetadata({
  title: 'AI 인용 레이더 - 내 블로그가 네이버 AI 브리핑에 인용되는지 확인',
  description:
    '블로그 주소만 넣으면 최근 글의 키워드를 뽑아 네이버 AI 브리핑이 내 글을 출처로 쓰는지 확인합니다. 인용이 빠지거나 새로 생기면 알려 줍니다.',
  path: '/citation-radar',
  keywords: ['AI 브리핑 인용', '블로그 AI 인용', '네이버 AI 브리핑 출처', '블로그 AI 인용수', '네이버 메이트'],
})

export default function CitationRadarLayout({ children }: { children: React.ReactNode }) {
  return children
}
