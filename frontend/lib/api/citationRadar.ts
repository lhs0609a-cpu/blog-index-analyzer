import apiClient from './client'

/**
 * AI 인용 레이더.
 *
 * 상태를 섞지 않는다: no_answer 는 '인용 안 됨'이 아니라 AI 답변이 없는 키워드이고,
 * failed 는 우리가 못 본 것이다.
 */
export type CitationState = 'cited' | 'not_cited' | 'no_answer' | 'failed' | 'pending'

export interface CitationSource {
  title: string
  url: string
  platform: string
  blog_id: string | null
}

export interface ScanResult {
  keyword: string
  post_title: string
  state: CitationState
  blog_source_count?: number
  sources: CitationSource[]
}

export interface RadarScan {
  id: string
  blog_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  total: number
  results: ScanResult[]
}

export interface RadarTarget {
  id: number
  blog_id: string
  keyword: string
  paused: boolean
  state: CitationState
  last_checked_at: string | null
  sources: CitationSource[]
  history: { at: string; has_answer: boolean; cited: boolean }[]
}

export interface RadarTargets {
  targets: RadarTarget[]
  limit: number
  every_days: number
}

export const startScan = async (blogId: string): Promise<RadarScan> =>
  (await apiClient.post('/api/citation-radar/scan', { blog_id: blogId }, { timeout: 40000 })).data

export const getScan = async (id: string): Promise<RadarScan> =>
  (await apiClient.get(`/api/citation-radar/scan/${id}`)).data

export const getTargets = async (): Promise<RadarTargets> =>
  (await apiClient.get('/api/citation-radar/targets')).data

export const trackKeywords = async (
  blogId: string,
  keywords: string[]
): Promise<{ added: number; skipped: number; limit: number }> =>
  (await apiClient.post('/api/citation-radar/targets', { blog_id: blogId, keywords })).data

export const untrackKeyword = async (id: number): Promise<void> => {
  await apiClient.delete(`/api/citation-radar/targets/${id}`)
}
