'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import toast from 'react-hot-toast'
import { useAuthStore } from '@/lib/stores/auth'
import { useNotificationSettings, type NotificationSettings } from '@/lib/hooks/useNotification'

const ROWS: { key: keyof NotificationSettings; label: string; description: string }[] = [
  { key: 'email_enabled', label: '이메일 알림', description: '순위 하락, AI 인용 변화를 가입한 이메일로 보냅니다' },
  { key: 'in_app_enabled', label: '사이트 알림', description: '상단 종 모양 알림창에 표시합니다' },
]

export default function NotificationSettingsClient() {
  const router = useRouter()
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const { settings, failed, update } = useNotificationSettings()

  useEffect(() => {
    if (!isAuthenticated) router.push('/login?next=/settings/notifications')
  }, [isAuthenticated, router])

  const toggle = async (key: keyof NotificationSettings) => {
    if (!settings) return
    if (await update({ [key]: !settings[key] })) toast.success('저장했습니다')
    else toast.error('저장하지 못했습니다')
  }

  return (
    <main className="max-w-xl mx-auto px-4 pt-28 pb-20">
      <h1 className="text-2xl font-bold text-gray-900 mb-6">알림 설정</h1>
      <div className="bg-white rounded-2xl border border-gray-200 divide-y divide-gray-100">
        {!settings ? (
          <p className="p-6 text-sm text-gray-500">{failed ? '설정을 불러오지 못했습니다. 새로고침 해주세요.' : '불러오는 중…'}</p>
        ) : (
          ROWS.map((row) => (
            <label key={row.key} className="flex items-center justify-between gap-4 p-5 cursor-pointer">
              <span>
                <span className="block font-medium text-gray-900">{row.label}</span>
                <span className="block text-sm text-gray-500 mt-0.5">{row.description}</span>
              </span>
              <input
                type="checkbox"
                checked={Boolean(settings[row.key])}
                onChange={() => toggle(row.key)}
                className="w-5 h-5 accent-[#0064FF]"
              />
            </label>
          ))
        )}
      </div>
    </main>
  )
}
