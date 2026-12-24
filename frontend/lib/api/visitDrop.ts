import apiClient from './client'

export type CauseLevel = 'strong' | 'possible' | 'clear' | 'unknown'
export type Span = 7 | 30 | 90

export interface DropCause {
  key: 'rank' | 'index' | 'demand' | 'posting' | 'market'
  title: string
  level: CauseLevel
  summary: string
  evidence: { text: string; url?: string | null }[]
  todo: string
  link: { href: string; label: string; keyword?: string } | null
}

export interface DropVisitors {
  now: number | null
  now_days: number
  before: number | null
  /** 기준을 어디서 가져왔나: 매일 기록 / 분석할 때 잰 평균 / 직접 입력 */
  source: 'daily' | 'snapshot' | 'input' | null
  change: number | null
  state: 'drop' | 'dip' | 'steady' | 'unknown'
}

export interface DropJob {
  id: string
  blog_id: string
  status: 'queued' | 'running' | 'done' | 'failed'
  created_at: string
  done_at: string | null
  error: string | null
  params: { span: Span; usual: number | null }
  /** 진행 중에는 steps 와 visitors 만 있다 */
  result: {
    steps: string[]
    moved_from: string | null
    visitors?: DropVisitors
    headline?: string
    body?: string
    causes?: DropCause[]
    period?: { now_from: string; now_to: string; before_from: string; before_to: string }
  } | null
}

export interface DropUsage {
  used: number
  limit: number
}

export const getDropOverview = async (): Promise<{ jobs: DropJob[]; usage: DropUsage }> =>
  (await apiClient.get('/api/visit-drop')).data

export const startDrop = async (blogId: string, span: Span, usual: number | null): Promise<DropJob> =>
  (await apiClient.post('/api/visit-drop', { blog_id: blogId, span, usual })).data

export const getDropJob = async (id: string): Promise<DropJob & { usage: DropUsage }> =>
  (await apiClient.get(`/api/visit-drop/jobs/${id}`)).data
