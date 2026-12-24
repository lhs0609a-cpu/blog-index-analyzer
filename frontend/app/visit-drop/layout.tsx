import { pageMetadata } from '@/lib/seo'

export const metadata = pageMetadata({
  title: '블로그 방문자 급락 원인 진단',
  description:
    '네이버 블로그 방문자가 갑자기 줄었을 때 검색 순위 하락, 검색 미노출, 키워드 검색량 감소, 발행 감소 중 무엇이 의심되는지 확인합니다.',
  path: '/visit-drop',
  keywords: ['블로그 방문자 급락', '블로그 방문자 감소', '블로그 조회수 하락', '블로그 저품질 확인'],
})

export default function VisitDropLayout({ children }: { children: React.ReactNode }) {
  return children
}
