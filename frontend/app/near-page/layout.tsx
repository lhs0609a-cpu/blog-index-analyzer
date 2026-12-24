import { pageMetadata } from '@/lib/seo'

export const metadata = pageMetadata({
  title: '조금만 고치면 1페이지 - 상위 글과 내 글 비교',
  description:
    '네이버 블로그탭 11~20위에 걸린 내 글을 찾고, 1페이지 글과 제목·내용·분량·소제목을 비교해 무엇을 고칠지 알려 줍니다.',
  path: '/near-page',
  keywords: ['블로그 상위노출', '블로그 순위 올리기', '블로그 글 수정', '블로그 상위 글 분석'],
})

export default function NearPageLayout({ children }: { children: React.ReactNode }) {
  return children
}
