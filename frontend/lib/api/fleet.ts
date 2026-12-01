import apiClient from './client'

export interface FleetPost {
  blog: string
  title: string
  link: string
  date: string
}

export interface FleetTwin {
  score: number
  shared: string[]
  a: FleetPost
  b: FleetPost
}

export interface FleetKeyword {
  keyword: string
  blogs: number
  posts: number
  by_blog: Record<string, number>
}

export interface FleetOverlap {
  eligible: boolean
  blogs_saved: number
  unlocked?: boolean
  blogs_checked?: number
  blogs_failed?: string[]
  blogs_capped?: boolean
  posts_checked?: number
  generated_at?: number
  twins_total?: number
  shared_keywords_total?: number
  pairs_total?: number
  twins?: FleetTwin[]
  shared_keywords?: FleetKeyword[]
  worst_pairs?: { pair: string; twins: number }[]
}

/** 여러 블로그 자기잠식 진단. 서버가 6시간 캐시한다. */
export async function getFleetOverlap(refresh = false): Promise<FleetOverlap> {
  const response = await apiClient.get('/api/fleet/overlap', {
    params: refresh ? { refresh: true } : undefined,
    timeout: 60000,
  })
  return response.data
}
