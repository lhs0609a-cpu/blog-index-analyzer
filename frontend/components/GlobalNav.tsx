'use client'

import { useState, useEffect, useRef } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { motion, AnimatePresence } from 'framer-motion'
import {
  Sparkles,
  Zap,
  Target,
  Menu,
  X,
  LogOut,
  CreditCard,
  Shield,
  ShieldCheck,
  Home,
  LayoutDashboard,
  Eye,
  GitBranch,
  BookOpen,
  SearchCheck,
  FileCheck,
  ChevronDown
} from 'lucide-react'
import { useAuthStore } from '@/lib/stores/auth'
import UsageIndicator from './UsageIndicator'
import NotificationCenter from './NotificationCenter'
import { BlspiMark } from './BlspiLogo'
import toast from 'react-hot-toast'

// 네비게이션 메뉴 아이템
const navItems = [
  {
    label: '블로그 분석',
    href: '/analyze',
    icon: Zap,
    badge: 'FREE',
    badgeColor: 'bg-[#0064FF] text-white',
    description: '40개 이상의 지표로 블로그 분석'
  },
  {
    label: '저품질 확인',
    href: '/blog-check',
    icon: ShieldCheck,
    badge: 'FREE',
    badgeColor: 'bg-[#0064FF] text-white',
    description: '최근 글이 검색에 나오는지 실제 색인 결과로 진단'
  },
  {
    label: '키워드 판정',
    href: '/keyword-check',
    icon: Target,
    badge: 'NEW',
    badgeColor: 'bg-emerald-500 text-white',
    description: '이 키워드로 1페이지 가능한지 실제 검색결과로 판정'
  },
  {
    label: 'AI 인용',
    href: '/citation-radar',
    icon: Sparkles,
    badge: 'NEW',
    badgeColor: 'bg-emerald-500 text-white',
    description: '네이버 AI 브리핑이 내 글을 인용하는지 확인'
  },
  {
    label: '1페이지 근접 글',
    href: '/near-page',
    icon: FileCheck,
    more: true,
    badge: 'NEW',
    badgeColor: 'bg-emerald-500 text-white',
    description: '11~20위 글을 찾아 상위 글과 비교하고 고칠 점 확인'
  },
  {
    label: '방문자 급락 진단',
    href: '/visit-drop',
    icon: FileCheck,
    more: true,
    badge: 'NEW',
    badgeColor: 'bg-emerald-500 text-white',
    description: '방문자가 줄어든 원인을 순위·노출·검색량으로 확인'
  },
  {
    label: '키워드 추천',
    href: '/keyword-recommend',
    icon: Target,
    more: true,
    badge: 'NEW',
    badgeColor: 'bg-emerald-500 text-white',
    description: '내 글 주제에서 노려볼 만한 키워드 찾기'
  },
  {
    label: '누락 진단',
    href: '/blog-check',
    icon: SearchCheck,
    more: true,
    description: '내 글이 검색에서 빠졌는지, 왜 빠졌는지, 어떻게 할지'
  },
  {
    label: '원고 점검',
    href: '/draft-check',
    icon: FileCheck,
    description: '발행 전에 상위 글과 비교 · 의료광고 위험 표현 점검'
  },
  {
    label: '광고 최적화',
    href: '/ad-optimizer',
    icon: Target,
    more: true,
    badge: 'PREMIUM',
    badgeColor: 'bg-gradient-to-r from-amber-500 to-red-500 text-white',
    description: 'AI가 찾아주는 가성비 광고 타겟팅'
  },
  {
    // 색인되는 콘텐츠(키워드 페이지·가이드)로 들어가는 유일한 상단 입구.
    //
    // 왜 네비에 있어야 하나: 사이트맵으로만 도달하는 페이지는 고아로 취급돼
    // 색인 우선순위가 떨어진다. 그런데 이 두 허브는 지금까지 **푸터 링크만**
    // 있었다 — 전 페이지에서 걸리는 내부 링크가 없으니 크롤러가 매번 맨
    // 아래까지 내려와야 닿았다. 네비는 모든 페이지에 렌더되므로 여기 한 줄이
    // 사이트 전체에서 허브로 가는 링크가 된다.
    label: '키워드 사전',
    href: '/keyword',
    icon: BookOpen,
    description: '키워드별 상위노출 난이도와 블로그 지수 가이드'
  },
  {
    label: '대시보드',
    href: '/dashboard',
    icon: LayoutDashboard,
    more: true,
    description: '내 분석 현황'
  }
]

export default function GlobalNav() {
  const pathname = usePathname()
  const { user, isAuthenticated, logout } = useAuthStore()
  const [mounted, setMounted] = useState(false)
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
  // 데스크톱 상단은 1200px 안에 로고·탭·사용량·요금제·로그아웃이 모두 들어가야 한다.
  // 탭 8개 + 배지를 한 줄에 다 넣으면 폭이 모자라 한글이 한 글자씩 세로로 꺾였다.
  // 그래서 자주 쓰는 5개만 탭으로 두고 나머지는 '더보기'로 접는다.
  const [moreOpen, setMoreOpen] = useState(false)
  const moreRef = useRef<HTMLDivElement>(null)
  useEffect(() => setMoreOpen(false), [pathname])
  useEffect(() => {
    if (!moreOpen) return
    const onDown = (event: MouseEvent) => {
      if (!moreRef.current?.contains(event.target as Node)) setMoreOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setMoreOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [moreOpen])

  useEffect(() => {
    setMounted(true)
  }, [])

  // 특정 페이지에서는 네비게이션 숨김 (로그인, 회원가입, 결제 페이지 등)
  const mobilePanel = useRef<HTMLDivElement>(null)
  useEffect(() => setMobileMenuOpen(false), [pathname])
  useEffect(() => {
    if (!mobileMenuOpen) return
    const previousFocus = document.activeElement as HTMLElement | null
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    mobilePanel.current?.querySelector<HTMLElement>('a, button')?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileMenuOpen(false)
      if (event.key === 'Tab') {
        const items = Array.from(mobilePanel.current?.querySelectorAll<HTMLElement>('a, button') || []).filter(el => el.getClientRects().length)
        const first = items[0], last = items[items.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
      }
    }
    const desktop = window.matchMedia('(min-width: 1280px)')
    const closeOnDesktop = () => { if (desktop.matches) setMobileMenuOpen(false) }
    desktop.addEventListener('change', closeOnDesktop)
    document.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = previousOverflow
      document.removeEventListener('keydown', onKey)
      desktop.removeEventListener('change', closeOnDesktop)
      previousFocus?.focus()
    }
  }, [mobileMenuOpen])
  const hideNavPages = ['/login', '/register', '/payment']
  if (hideNavPages.some(page => pathname?.startsWith(page))) {
    return null
  }

  const handleLogout = () => {
    logout()
    toast.success('로그아웃되었습니다')
    setMobileMenuOpen(false)
  }

  const isActive = (href: string) => {
    if (href === '/') return pathname === '/'
    // ⚠️ 경로 경계까지 봐야 한다. 단순 startsWith 면 '/keyword' 가
    // '/keyword-check'·'/keyword-search' 까지 삼켜 탭 두 개가 동시에 켜진다.
    return pathname === href || !!pathname?.startsWith(`${href}/`)
  }

  return (
    <>
      {/* Desktop Navigation */}
      <header className="brand-navigation fixed top-0 left-0 right-0 z-50">
        <div className="mx-4 mt-4">
          <div className="backdrop-blur-2xl bg-white/80 border border-gray-200/50 rounded-2xl px-4 py-3 shadow-lg shadow-gray-200/50">
            <div className="flex items-center justify-between gap-4">
              {/* Logo */}
              <Link href="/" aria-label="블스피 홈" className="flex items-center gap-2 flex-shrink-0">
                <motion.div
                  className="relative w-9 h-9"
                  whileHover={{ scale: 1.08, rotate: 4 }}
                  transition={{ type: 'spring', stiffness: 320, damping: 18 }}
                >
                  <BlspiMark className="w-9 h-9 drop-shadow-[0_4px_12px_rgba(0,100,255,0.32)]" />
                </motion.div>
                <span className="text-lg font-black tracking-tight gradient-text hidden sm:block">블스피</span>
              </Link>

              {/* Desktop Menu */}
              <nav aria-label="주 메뉴" className="hidden xl:flex items-center gap-0.5 flex-1 min-w-0 justify-center whitespace-nowrap">
                {navItems.filter(item => !item.more).map((item) => {
                  const active = isActive(item.href)
                  return (
                    <Link
                      key={item.label}
                      href={item.href}
                      aria-current={active ? 'page' : undefined}
                      className={`nav-tab shrink-0 rounded-xl px-3 py-2 text-[14px] font-semibold tracking-[-0.02em] transition-colors ${
                        active
                          ? 'bg-[#0064FF] text-white shadow-md shadow-[#0064FF]/20'
                          : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'
                      }`}
                    >
                      {item.label}
                      {item.badge === 'NEW' && !active && (
                        <span aria-hidden className="ml-1 inline-block h-1.5 w-1.5 -translate-y-2 rounded-full bg-emerald-500" />
                      )}
                    </Link>
                  )
                })}

                <div ref={moreRef} className="relative shrink-0">
                  <button
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded={moreOpen}
                    onClick={() => setMoreOpen(open => !open)}
                    className={`flex items-center gap-1 rounded-xl px-3 py-2 text-[14px] font-semibold tracking-[-0.02em] transition-colors ${
                      navItems.some(item => item.more && isActive(item.href)) || moreOpen
                        ? 'bg-gray-100 text-gray-900'
                        : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'
                    }`}
                  >
                    더보기
                    <ChevronDown className={`w-4 h-4 transition-transform ${moreOpen ? 'rotate-180' : ''}`} />
                  </button>
                  <AnimatePresence>
                    {moreOpen && (
                      <motion.div
                        role="menu"
                        initial={{ opacity: 0, y: -6 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -6 }}
                        transition={{ duration: 0.15 }}
                        className="absolute left-1/2 top-full z-50 mt-2 w-72 -translate-x-1/2 rounded-2xl border border-gray-100 bg-white p-2 shadow-xl whitespace-normal"
                      >
                        {navItems.filter(item => item.more).map((item) => {
                          const Icon = item.icon
                          const active = isActive(item.href)
                          return (
                            <Link
                              key={item.label}
                              href={item.href}
                              role="menuitem"
                              onClick={() => setMoreOpen(false)}
                              className={`flex items-start gap-3 rounded-xl px-3 py-2.5 transition-colors ${active ? 'bg-blue-50' : 'hover:bg-gray-50'}`}
                            >
                              <Icon className="mt-0.5 h-4 w-4 shrink-0 text-[#0064FF]" />
                              <span className="min-w-0">
                                <span className="flex items-center gap-1.5 text-sm font-semibold text-gray-900">
                                  {item.label}
                                  {item.badge && (
                                    <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${item.badgeColor}`}>{item.badge}</span>
                                  )}
                                </span>
                                <span className="mt-0.5 block text-xs leading-snug text-gray-500">{item.description}</span>
                              </span>
                            </Link>
                          )
                        })}
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              </nav>

              {/* Right Section */}
              {!mounted ? (
                <div className="w-32 h-9 bg-gray-200 rounded-xl animate-pulse" />
              ) : isAuthenticated ? (
                <div className="flex items-center gap-2">
                  <div className="hidden md:block">
                    <UsageIndicator />
                  </div>
                  <NotificationCenter />
                  <Link href="/pricing" className="hidden md:block">
                    <motion.button
                      whileHover={{ scale: 1.05 }}
                      whileTap={{ scale: 0.95 }}
                      className="px-3 py-2 text-sm font-medium text-gray-600 hover:text-[#0064FF] transition-colors flex items-center gap-1"
                    >
                      <CreditCard className="w-4 h-4 gi3d" />
                      <span className="hidden xl:inline">요금제</span>
                    </motion.button>
                  </Link>
                  <span className="hidden 2xl:block text-sm font-medium text-gray-600 max-w-[100px] truncate">
                    {user?.name}님
                  </span>
                  {user?.is_admin && (
                    <Link href="/admin">
                      <motion.button
                        whileHover={{ scale: 1.05 }}
                        whileTap={{ scale: 0.95 }}
                        className="p-2 rounded-xl bg-blue-50 border border-blue-100"
                        title="관리자"
                      >
                        <Shield className="w-4 h-4 text-[#0064FF] gi3d" />
                      </motion.button>
                    </Link>
                  )}
                  <motion.button
                    whileHover={{ scale: 1.05 }}
                    whileTap={{ scale: 0.95 }}
                    onClick={handleLogout}
                    className="p-2 rounded-xl hover:bg-gray-100 transition-colors"
                    title="로그아웃"
                  >
                    <LogOut className="w-4 h-4 text-gray-500 gi3d" />
                  </motion.button>

                  {/* Mobile Menu Button */}
                  <motion.button
                    whileHover={{ scale: 1.05 }}
                    whileTap={{ scale: 0.95 }}
                    aria-label="메뉴 열기"
                    aria-expanded={mobileMenuOpen}
                    onClick={() => setMobileMenuOpen(true)}
                    className="xl:hidden p-2 rounded-xl hover:bg-gray-100 transition-colors"
                  >
                    <Menu className="w-5 h-5 text-gray-600 gi3d" />
                  </motion.button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <Link href="/pricing" className="hidden md:block">
                    <motion.button
                      whileHover={{ scale: 1.05 }}
                      whileTap={{ scale: 0.95 }}
                      className="px-3 py-2 text-sm font-semibold text-[#0064FF] hover:text-[#0050CC] transition-colors flex items-center gap-1"
                    >
                      <Sparkles className="w-4 h-4 gi3d" />
                      요금제 보기
                    </motion.button>
                  </Link>
                  <Link href="/login">
                    <motion.button
                      whileHover={{ scale: 1.05 }}
                      whileTap={{ scale: 0.95 }}
                      className="px-4 py-2 text-sm font-medium border border-gray-300 rounded-xl hover:bg-gray-50 transition-colors"
                    >
                      로그인
                    </motion.button>
                  </Link>
                  <Link href="/register" className="hidden sm:block">
                    <motion.button
                      whileHover={{ scale: 1.05 }}
                      whileTap={{ scale: 0.95 }}
                      className="px-4 py-2 text-sm font-bold bg-[#0064FF] text-white rounded-xl hover:shadow-lg hover:shadow-[#0064FF]/20 transition-shadow"
                    >
                      시작하기
                    </motion.button>
                  </Link>

                  {/* Mobile Menu Button */}
                  <motion.button
                    whileHover={{ scale: 1.05 }}
                    whileTap={{ scale: 0.95 }}
                    aria-label="메뉴 열기"
                    aria-expanded={mobileMenuOpen}
                    onClick={() => setMobileMenuOpen(true)}
                    className="xl:hidden p-2 rounded-xl hover:bg-gray-100 transition-colors"
                  >
                    <Menu className="w-5 h-5 text-gray-600 gi3d" />
                  </motion.button>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Mobile Menu Overlay */}
      <AnimatePresence>
        {mobileMenuOpen && (
          <>
            {/* Backdrop */}
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setMobileMenuOpen(false)}
              className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50 xl:hidden"
            />

            {/* Menu Panel */}
            <motion.div
              initial={{ x: '100%' }}
              animate={{ x: 0 }}
              exit={{ x: '100%' }}
              transition={{ type: 'spring', damping: 25, stiffness: 300 }}
              ref={mobilePanel}
              role="dialog"
              aria-modal="true"
              aria-label="주 메뉴"
              className="fixed top-0 right-0 bottom-0 w-80 bg-white shadow-2xl z-50 xl:hidden overflow-y-auto"
            >
              {/* Header */}
              <div className="flex items-center justify-between p-4 border-b">
                <Link href="/" onClick={() => setMobileMenuOpen(false)} className="flex items-center gap-2">
                  <BlspiMark className="w-9 h-9 drop-shadow-[0_4px_12px_rgba(0,100,255,0.32)]" />
                  <span className="text-lg font-black tracking-tight gradient-text">블스피</span>
                </Link>
                <button
                  aria-label="메뉴 닫기"
                  onClick={() => setMobileMenuOpen(false)}
                  className="p-2 rounded-xl hover:bg-gray-100 transition-colors"
                >
                  <X className="w-5 h-5 text-gray-600 gi3d" />
                </button>
              </div>

              {/* User Info */}
              {isAuthenticated && (
                <div className="p-4 border-b bg-gray-50">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-full bg-[#0064FF] flex items-center justify-center text-white font-bold">
                      {user?.name?.charAt(0) || 'U'}
                    </div>
                    <div>
                      <p className="font-semibold text-gray-900">{user?.name}님</p>
                      <p className="text-sm text-gray-500">{user?.email}</p>
                    </div>
                  </div>
                  <div className="mt-3">
                    <UsageIndicator />
                  </div>
                </div>
              )}

              {/* Menu Items */}
              <div className="p-4 space-y-2">
                <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">메인 메뉴</p>

                <Link href="/" onClick={() => setMobileMenuOpen(false)}>
                  <div className={`flex items-center gap-3 px-3 py-3 rounded-xl transition-colors ${
                    pathname === '/' ? 'bg-[#0064FF] text-white' : 'hover:bg-gray-100'
                  }`}>
                    <Home className="w-5 h-5 gi3d" />
                    <span className="font-medium">홈</span>
                  </div>
                </Link>

                {navItems.map((item) => {
                  const Icon = item.icon
                  const active = isActive(item.href)
                  return (
                    <Link key={item.label} href={item.href} onClick={() => setMobileMenuOpen(false)}>
                      <div className={`flex items-center gap-3 px-3 py-3 rounded-xl transition-colors ${
                        active ? 'bg-[#0064FF] text-white' : 'hover:bg-gray-100'
                      }`}>
                        <Icon className="w-5 h-5" />
                        <span className="font-medium flex-1">{item.label}</span>
                        {item.badge && (
                          <span className={`px-2 py-0.5 text-xs font-bold rounded ${
                            active ? 'bg-white/20 text-white' : item.badgeColor
                          }`}>
                            {item.badge}
                          </span>
                        )}
                      </div>
                    </Link>
                  )
                })}
              </div>

              {/* Bottom Section */}
              <div className="p-4 border-t space-y-2">
                <Link href="/pricing" onClick={() => setMobileMenuOpen(false)}>
                  <div className="flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-gray-100 transition-colors">
                    <CreditCard className="w-5 h-5 text-gray-600 gi3d" />
                    <span className="font-medium">요금제</span>
                  </div>
                </Link>

                {isAuthenticated ? (
                  <>
                    {user?.is_admin && (
                      <Link href="/admin" onClick={() => setMobileMenuOpen(false)}>
                        <div className="flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-gray-100 transition-colors">
                          <Shield className="w-5 h-5 text-[#0064FF] gi3d" />
                          <span className="font-medium">관리자</span>
                        </div>
                      </Link>
                    )}
                    <button
                      onClick={handleLogout}
                      className="w-full flex items-center gap-3 px-3 py-3 rounded-xl hover:bg-red-50 text-red-600 transition-colors"
                    >
                      <LogOut className="w-5 h-5 gi3d" />
                      <span className="font-medium">로그아웃</span>
                    </button>
                  </>
                ) : (
                  <div className="space-y-2 pt-2">
                    <Link href="/login" onClick={() => setMobileMenuOpen(false)}>
                      <button className="w-full py-3 px-4 border border-gray-300 rounded-xl font-medium hover:bg-gray-50 transition-colors">
                        로그인
                      </button>
                    </Link>
                    <Link href="/register" onClick={() => setMobileMenuOpen(false)}>
                      <button className="w-full py-3 px-4 bg-[#0064FF] text-white rounded-xl font-bold hover:shadow-lg transition-shadow">
                        시작하기
                      </button>
                    </Link>
                  </div>
                )}
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>
    </>
  )
}
