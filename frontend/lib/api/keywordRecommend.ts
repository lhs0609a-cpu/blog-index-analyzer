import apiClient from './client'

export interface RecommendRun {
  blog_id: string
  /** 판정 결과는 getKeywordDeep(job_id) 로 하나씩 받는다 */
  keywords: { keyword: string; volume: number; job_id: string }[]
}

export const startRecommend = async (blogId: string): Promise<RecommendRun> =>
  (await apiClient.post('/api/keyword-recommend', { blog_id: blogId }, { timeout: 60000 })).data
