import apiClient from './client'

export type RankState = 'page1' | 'near' | 'far' | 'out' | 'unknown'

export interface ScanItem {
  keyword: string
  /** null 은 검색량을 못 잰 것 */
  volume: number | null
  rank: number | null
  state: RankState
  post_title: string
  post_url: string | null
}

export interface CompareResult {
  rank: number | null
  state: RankState
  mine: { title: string; url: string }
  /** edited: true 고침 / false 그대로 / null 알 수 없음 */
  previous: { rank: number | null; state: RankState; at: string; edited: boolean | null } | null
  metrics: { field: string; label: string; unit: string; mine: number; median: number; min: number; max: number }[]
  topics: { term: string; used: number; example: { text: string; url: string } | null }[]
  actions: { field: string; title: string; why: string; how: string }[]
  tops: { rank: number; title: string; url: string; headings: string[] }[]
}

interface JobBase {
  id: string
  blog_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  created_at: string
  done_at: string | null
  error: string | null
}
export interface ScanJob extends JobBase {
  kind: 'scan'
  keyword: null
  result: { total: number; items: ScanItem[]; moved_from: string | null } | null
}
export interface CompareJob extends JobBase {
  kind: 'compare'
  keyword: string
  result: CompareResult | null
}

export interface NearUsage {
  keywords: number
  scan: { used: number; limit: number }
  compare: { used: number; limit: number }
}

export const getNearOverview = async (): Promise<{
  scan: ScanJob | null
  compares: CompareJob[]
  usage: NearUsage
}> => (await apiClient.get('/api/near-page')).data

export const startNearScan = async (blogId: string): Promise<ScanJob> =>
  (await apiClient.post('/api/near-page/scan', { blog_id: blogId })).data

export const startNearCompare = async (blogId: string, keyword: string): Promise<CompareJob> =>
  (await apiClient.post('/api/near-page/compare', { blog_id: blogId, keyword })).data

export const getNearJob = async (id: string): Promise<(ScanJob | CompareJob) & { usage: NearUsage }> =>
  (await apiClient.get(`/api/near-page/jobs/${id}`)).data
