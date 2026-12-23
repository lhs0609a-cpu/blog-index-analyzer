'use client'

import { useCallback, useEffect, useState } from 'react'
import { getApiUrl } from '@/lib/api/apiConfig'
import { authHeaders } from '@/lib/api/limits'
import { useAuthStore } from '@/lib/stores/auth'

/**
 * 알림 훅.
 *
 * 예전에는 localStorage 의 임의 id 로 조회해서, 서버가 회원 id 로 쌓은 알림이 단 한 건도
 * 보이지 않았다. 지금은 로그인한 회원 id 와 토큰으로만 부른다.
 *
 * apiClient 를 쓰지 않는 이유: 그쪽은 401 이면 로그인 화면으로 보낸다. 뒤에서 도는
 * 알림 조회가 보던 화면을 치워 버리면 안 된다.
 */

const POLL_MS = 5 * 60 * 1000

export interface AppNotification {
  id: number
  category: string
  title: string
  message: string
  data?: { url?: string; kind?: string } | null
  is_read: boolean
  created_at: string
}

export interface NotificationSettings {
  email_enabled: boolean
  in_app_enabled: boolean
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T | null> {
  try {
    const res = await fetch(`${getApiUrl()}/api/notifications${path}`, {
      ...init,
      headers: authHeaders({ 'Content-Type': 'application/json' }),
    })
    if (!res.ok) return null
    const body = await res.json()
    return body?.success ? (body as T) : null
  } catch {
    return null
  }
}

export function useNotifications() {
  const userId = useAuthStore((s) => (s.isAuthenticated ? s.user?.id : undefined))
  const [notifications, setNotifications] = useState<AppNotification[]>([])
  const [unreadCount, setUnreadCount] = useState(0)
  const [isLoading, setIsLoading] = useState(false)
  const [failed, setFailed] = useState(false)

  const refreshCount = useCallback(async () => {
    if (!userId || document.hidden) return
    const r = await call<{ unread_count: number }>(`/user/${userId}/unread-count`)
    if (r) setUnreadCount(r.unread_count || 0)
  }, [userId])

  useEffect(() => {
    if (!userId) {
      setNotifications([])
      setUnreadCount(0)
      return
    }
    refreshCount()
    const timer = setInterval(refreshCount, POLL_MS)
    window.addEventListener('focus', refreshCount)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', refreshCount)
    }
  }, [userId, refreshCount])

  const load = useCallback(async () => {
    if (!userId) return
    setIsLoading(true)
    const r = await call<{ notifications: AppNotification[]; unread_count: number }>(`/user/${userId}`)
    // 실패를 "알림이 없습니다"로 보여주지 않는다
    setFailed(!r)
    if (r) {
      setNotifications(r.notifications || [])
      setUnreadCount(r.unread_count || 0)
    }
    setIsLoading(false)
  }, [userId])

  const markAsRead = useCallback(async (id: number) => {
    if (!(await call(`/${id}/read`, { method: 'PUT' }))) return
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)))
    setUnreadCount((c) => Math.max(0, c - 1))
  }, [])

  const markAllAsRead = useCallback(async () => {
    if (!userId || !(await call(`/user/${userId}/read-all`, { method: 'PUT' }))) return
    setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
    setUnreadCount(0)
  }, [userId])

  const deleteNotification = useCallback(
    async (id: number) => {
      if (!(await call(`/${id}`, { method: 'DELETE' }))) return
      setNotifications((prev) => prev.filter((n) => n.id !== id))
      refreshCount()
    },
    [refreshCount]
  )

  return { notifications, unreadCount, isLoading, failed, load, markAsRead, markAllAsRead, deleteNotification }
}

export function useNotificationSettings() {
  const userId = useAuthStore((s) => (s.isAuthenticated ? s.user?.id : undefined))
  const [settings, setSettings] = useState<NotificationSettings | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!userId) return
    call<{ settings: NotificationSettings }>(`/user/${userId}/settings`).then((r) => {
      setFailed(!r)
      if (r) setSettings(r.settings)
    })
  }, [userId])

  const update = useCallback(
    async (patch: Partial<NotificationSettings>) => {
      const r = await call<{ settings: NotificationSettings }>(`/user/${userId}/settings`, {
        method: 'PUT',
        body: JSON.stringify(patch),
      })
      if (r) setSettings(r.settings)
      return Boolean(r)
    },
    [userId]
  )

  return { settings, failed, update }
}
