'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { Bell, Check, CheckCheck, ChevronRight, Settings, Trash2 } from 'lucide-react'
import { useNotifications } from '@/lib/hooks/useNotification'

/** 서버 시각은 UTC 인데 Z 가 없다. 그대로 읽으면 방금 온 알림이 '9시간 전'이 된다. */
function timeAgo(value: string): string {
  const t = new Date(value.replace(' ', 'T') + (/Z|\+/.test(value) ? '' : 'Z')).getTime()
  if (Number.isNaN(t)) return ''
  const m = Math.floor((Date.now() - t) / 60_000)
  if (m < 1) return '방금 전'
  if (m < 60) return `${m}분 전`
  if (m < 1440) return `${Math.floor(m / 60)}시간 전`
  if (m < 10080) return `${Math.floor(m / 1440)}일 전`
  return new Date(t).toLocaleDateString('ko-KR')
}

export default function NotificationCenter() {
  const [open, setOpen] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const { notifications, unreadCount, isLoading, failed, load, markAsRead, markAllAsRead, deleteNotification } =
    useNotifications()

  useEffect(() => {
    if (!open) return
    load()
    const outside = (e: MouseEvent) => {
      if (panel.current && !panel.current.contains(e.target as Node)) setOpen(false)
    }
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', esc)
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', esc)
    }
  }, [open, load])

  const empty = isLoading ? '불러오는 중…' : failed ? '알림을 불러오지 못했습니다' : '새 알림이 없습니다'

  return (
    <div className="relative" ref={panel}>
      <button
        onClick={() => setOpen(!open)}
        aria-label={unreadCount > 0 ? `알림 ${unreadCount}개` : '알림'}
        aria-expanded={open}
        className="relative p-2 rounded-xl hover:bg-gray-100 transition-colors"
      >
        <Bell className="w-5 h-5 text-gray-600" />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] flex items-center justify-center bg-red-500 text-white text-[11px] font-bold rounded-full px-1">
            {unreadCount > 99 ? '99+' : unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="fixed inset-x-3 top-16 sm:absolute sm:inset-x-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96 whitespace-normal bg-white rounded-2xl shadow-xl border border-gray-200 overflow-hidden z-50">
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-100">
            <h3 className="font-bold text-gray-900">알림</h3>
            {unreadCount > 0 && (
              <button onClick={markAllAsRead} className="text-xs text-gray-500 hover:text-gray-900 inline-flex items-center gap-1">
                <CheckCheck className="w-4 h-4" /> 모두 읽음
              </button>
            )}
          </div>

          <div className="max-h-[60vh] overflow-y-auto divide-y divide-gray-50">
            {notifications.length === 0 ? (
              <p className="py-12 text-center text-sm text-gray-400">{empty}</p>
            ) : (
              notifications.map((n) => (
                <div key={n.id} className={`p-4 ${n.is_read ? '' : 'bg-blue-50/50'}`}>
                  <div className="flex items-start justify-between gap-2">
                    <h4 className="text-sm font-medium text-gray-900">{n.title}</h4>
                    <span className="text-xs text-gray-400 whitespace-nowrap">{timeAgo(n.created_at)}</span>
                  </div>
                  <p className="text-sm text-gray-500 mt-1 line-clamp-3">{n.message}</p>
                  <div className="flex items-center gap-3 mt-2 text-xs">
                    {!n.is_read && (
                      <button onClick={() => markAsRead(n.id)} className="text-blue-600 inline-flex items-center gap-1">
                        <Check className="w-3 h-3" /> 읽음
                      </button>
                    )}
                    <button
                      onClick={() => deleteNotification(n.id)}
                      className="text-gray-400 hover:text-red-500 inline-flex items-center gap-1"
                    >
                      <Trash2 className="w-3 h-3" /> 삭제
                    </button>
                    {n.data?.url?.startsWith('/') && (
                      <Link
                        href={n.data.url}
                        onClick={() => {
                          if (!n.is_read) markAsRead(n.id)
                          setOpen(false)
                        }}
                        className="ml-auto text-blue-600 inline-flex items-center"
                      >
                        자세히 <ChevronRight className="w-3 h-3" />
                      </Link>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <Link
            href="/settings/notifications"
            onClick={() => setOpen(false)}
            className="flex items-center justify-center gap-2 border-t border-gray-100 p-3 text-sm text-gray-500 hover:text-[#0064FF]"
          >
            <Settings className="w-4 h-4" /> 알림 설정
          </Link>
        </div>
      )}
    </div>
  )
}
