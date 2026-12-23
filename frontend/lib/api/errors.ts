import type { LimitHit } from './limits'

type AxiosLike = { response?: { status?: number; data?: { detail?: unknown } } }

/** 서버가 사람에게 하려던 말. 없으면 fallback. */
export function errorMessage(error: unknown, fallback: string): string {
  const detail = (error as AxiosLike)?.response?.data?.detail
  if (typeof detail === 'string') return detail
  const message = (detail as { message?: unknown } | undefined)?.message
  return typeof message === 'string' ? message : fallback
}

/** axios 오류가 하루 한도 초과인지. 과부하 429 는 null 이다(lib/api/limits 와 같은 규칙). */
export function limitHitFromError(error: unknown): LimitHit | null {
  const res = (error as AxiosLike)?.response
  const d = res?.data?.detail as Record<string, unknown> | undefined
  if (res?.status !== 429 || d?.error_code !== 'DAILY_LIMIT_EXCEEDED') return null
  return {
    limit: typeof d.limit === 'number' ? d.limit : 0,
    audience: d.authenticated === false ? 'guest' : 'member',
    recentBlockDays: typeof d.recent_block_days === 'number' ? d.recent_block_days : 0,
  }
}
