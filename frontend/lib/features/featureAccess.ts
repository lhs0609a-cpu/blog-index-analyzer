/**
 * Feature Access Configuration
 * Mirrors the backend feature_access.py configuration
 */

export type Plan = 'guest' | 'free' | 'basic' | 'pro' | 'business'
export type AccessLevel = 'none' | 'limited' | 'full'

export interface FeatureConfig {
  name: string
  displayName: string
  description: string
  category: string
  access: Record<Plan, AccessLevel>
  limits?: Record<Plan, Record<string, any>>
}

export interface FeatureAccessInfo {
  allowed: boolean
  accessLevel: AccessLevel
  limits?: Record<string, any>
  upgradeHint?: string
}

// Feature Categories (Simplified)
export const CATEGORIES: Record<string, string> = {
  content: '콘텐츠 제작',
  analysis: '분석 & 추적',
  premium: '프리미엄 전용'
}

// Plan Info
export const PLAN_INFO: Record<Plan, { name: string; price: number; priceYearly: number; dailyLimit: number; badge: string }> = {
  guest: { name: '비회원', price: 0, priceYearly: 0, dailyLimit: 5, badge: '' },
  free: { name: '무료', price: 0, priceYearly: 0, dailyLimit: 3, badge: '' },
  basic: { name: '베이직', price: 9900, priceYearly: 95000, dailyLimit: 30, badge: 'Basic' },
  pro: { name: '프로', price: 19900, priceYearly: 191000, dailyLimit: 100, badge: 'Pro' },
  business: { name: '업체용', price: 49900, priceYearly: 479000, dailyLimit: -1, badge: 'Business' }
}

// Plan-level limits (for pricing page display)
// 숫자의 출처는 백엔드 flyio-backend/database/subscription_db.py PLAN_LIMITS 다.
// 서버가 실제로 막는 값과 다르면 화면이 거짓말을 한다 — 바꿀 때는 둘을 같이 바꾼다.
export interface PlanLimits {
  keywordSearchDaily: number
  blogAnalysisDaily: number
  /** 새 글 감시 블로그 수. 서버 PLAN_LIMITS.post_watch_blogs 와 같아야 한다. */
  postWatchBlogs: number
  /** AI 인용 레이더 자동 확인 키워드 수 / 주기(일), 키워드 추천 후보 수. 서버 PLAN_LIMITS 와 같아야 한다. */
  citationRadarKeywords: number
  citationRadarEveryDays: number
  keywordRecommendCount: number
  /** 1페이지 근접 글: 한 번에 재는 키워드 수 / 하루 비교 횟수. 서버 near_page_* 와 같아야 한다. */
  nearPageKeywords: number
  nearPageCompareDaily: number
  /** 방문자 급락 진단 하루 횟수. 서버 visit_drop_daily 와 같아야 한다. */
  visitDropDaily: number
  searchResultsCount: number
  historyDays: number
  competitorCompare: number
  rankAlert: boolean
  excelExport: boolean
  apiAccess: boolean
  teamMembers: number
}

export const PLAN_LIMITS: Record<Exclude<Plan, 'guest'>, PlanLimits> = {
  free: {
    keywordSearchDaily: 5,  // 3→5 (2026-10-21) — 서버 PLAN_LIMITS 와 같아야 한다
    postWatchBlogs: 1,
    citationRadarKeywords: 0,
    citationRadarEveryDays: 0,
    keywordRecommendCount: 3,
    nearPageKeywords: 3,
    nearPageCompareDaily: 1,
    visitDropDaily: 1,
    blogAnalysisDaily: 5,   // 1→5 (2026-10-21) — 비회원(1회)보다 커야 가입할 이유가 생긴다
    searchResultsCount: 5,  // P0: 10→5 결과 제한
    historyDays: 0,
    competitorCompare: 0,
    rankAlert: false,
    excelExport: false,
    apiAccess: false,
    teamMembers: 1
  },
  basic: {
    keywordSearchDaily: 30,
    postWatchBlogs: 3,
    citationRadarKeywords: 10,
    citationRadarEveryDays: 7,
    keywordRecommendCount: 5,
    nearPageKeywords: 8,
    nearPageCompareDaily: 5,
    visitDropDaily: 3,
    blogAnalysisDaily: 10,
    searchResultsCount: 10,
    historyDays: 30,
    competitorCompare: 3,
    rankAlert: false,
    excelExport: false,
    apiAccess: false,
    teamMembers: 1
  },
  pro: {
    keywordSearchDaily: 100,
    postWatchBlogs: 10,
    citationRadarKeywords: 30,
    citationRadarEveryDays: 1,
    keywordRecommendCount: 8,
    nearPageKeywords: 15,
    nearPageCompareDaily: 20,
    visitDropDaily: 10,
    blogAnalysisDaily: 50,
    searchResultsCount: 20,
    historyDays: 90,
    competitorCompare: 10,
    rankAlert: true,
    excelExport: true,
    apiAccess: false,
    teamMembers: 3
  },
  business: {
    keywordSearchDaily: -1,
    postWatchBlogs: 30,
    citationRadarKeywords: 100,
    citationRadarEveryDays: 1,
    keywordRecommendCount: 8,
    nearPageKeywords: 15,
    nearPageCompareDaily: 50,
    visitDropDaily: 30,
    blogAnalysisDaily: -1,
    searchResultsCount: 50,
    historyDays: -1,
    competitorCompare: -1,
    rankAlert: true,
    excelExport: true,
    apiAccess: true,
    teamMembers: 10
  }
}

// Helper to get plan limits for pricing display
export function getPlanLimits(plan: Exclude<Plan, 'guest'>): PlanLimits {
  return PLAN_LIMITS[plan]
}

// Core Features (8 + extras)
export const FEATURES: Record<string, FeatureConfig> = {
  // Content Creation (4)
  title: {
    name: 'title',
    displayName: 'AI 제목 생성',
    description: 'AI가 클릭률 높은 제목을 생성합니다',
    category: 'content',
    access: { guest: 'limited', free: 'limited', basic: 'full', pro: 'full', business: 'full' },
    limits: { guest: { maxTitles: 3 }, free: { maxTitles: 5 }, basic: { maxTitles: -1 }, pro: { maxTitles: -1 }, business: { maxTitles: -1 } }
  },
  blueocean: {
    name: 'blueocean',
    displayName: '키워드 발굴',
    description: '경쟁이 낮은 블루오션 키워드를 발굴합니다',
    category: 'content',
    access: { guest: 'limited', free: 'limited', basic: 'full', pro: 'full', business: 'full' },
    limits: { guest: { maxKeywords: 5 }, free: { maxKeywords: 10 }, basic: { maxKeywords: -1 }, pro: { maxKeywords: -1 }, business: { maxKeywords: -1 } }
  },
  writing: {
    name: 'writing',
    displayName: '글쓰기 가이드',
    description: 'SEO 최적화 글쓰기 가이드를 제공합니다',
    category: 'content',
    access: { guest: 'limited', free: 'limited', basic: 'full', pro: 'full', business: 'full' }
  },
  hashtag: {
    name: 'hashtag',
    displayName: '해시태그 추천',
    description: '최적의 해시태그를 추천합니다',
    category: 'content',
    access: { guest: 'full', free: 'full', basic: 'full', pro: 'full', business: 'full' }
  },

  // Analysis & Tracking (4)
  clone: {
    name: 'clone',
    displayName: '블로그 분석',
    description: '블로그 지수와 전략을 분석합니다',
    category: 'analysis',
    access: { guest: 'limited', free: 'limited', basic: 'full', pro: 'full', business: 'full' }
  },
  // 키 이름·한도는 백엔드 feature_config/feature_access.py 의 "keywordSearch" 와 같다.
  // (예전 키 'keywordAnalysis' 는 백엔드에 없고, 화면은 'keywordSearch' 를 찾고 있어
  //  유료 회원도 '존재하지 않는 기능'으로 잠겼다.)
  keywordSearch: {
    name: 'keywordSearch',
    displayName: '키워드 검색',
    description: '키워드별 블로그 상위 노출 분석',
    category: 'analysis',
    access: { guest: 'limited', free: 'limited', basic: 'limited', pro: 'limited', business: 'full' },
    limits: {
      guest: { maxKeywords: 5, treeExpansion: false },
      free: { maxKeywords: 10, treeExpansion: false },
      basic: { maxKeywords: 30, treeExpansion: true },
      pro: { maxKeywords: 50, treeExpansion: true },
      business: { maxKeywords: 100, treeExpansion: true }
    }
  },
  ranktrack: {
    name: 'ranktrack',
    displayName: '순위 추적',
    description: '키워드별 순위 변화를 추적합니다',
    category: 'analysis',
    access: { guest: 'none', free: 'none', basic: 'limited', pro: 'full', business: 'full' },
    limits: { basic: { maxKeywords: 10 }, pro: { maxKeywords: -1 }, business: { maxKeywords: -1 } }
  },
  trend: {
    name: 'trend',
    displayName: '트렌드 분석',
    description: '키워드 트렌드를 분석합니다',
    category: 'analysis',
    access: { guest: 'none', free: 'none', basic: 'full', pro: 'full', business: 'full' }
  },

  // Premium Features
  adOptimizer: {
    name: 'adOptimizer',
    displayName: '광고 최적화',
    description: '네이버 검색광고 키워드·입찰·예산을 진단하고 대량으로 관리합니다',
    category: 'premium',
    access: { guest: 'none', free: 'none', basic: 'none', pro: 'full', business: 'full' }
  }
}

/**
 * Get feature access info for a specific plan
 */
export function getFeatureAccess(featureName: string, plan: Plan): FeatureAccessInfo {
  const feature = FEATURES[featureName]
  if (!feature) {
    return {
      allowed: false,
      accessLevel: 'none',
      upgradeHint: '존재하지 않는 기능입니다'
    }
  }

  const accessLevel = feature.access[plan] || 'none'
  const result: FeatureAccessInfo = {
    allowed: accessLevel !== 'none',
    accessLevel,
    limits: feature.limits?.[plan]
  }

  // Add upgrade hints
  if (accessLevel === 'none') {
    const plans: Plan[] = ['free', 'basic', 'pro', 'business']
    for (const p of plans) {
      if (feature.access[p] !== 'none') {
        result.upgradeHint = `${PLAN_INFO[p].name} 플랜 이상에서 사용 가능합니다`
        break
      }
    }
  } else if (accessLevel === 'limited') {
    const plans: Plan[] = ['basic', 'pro', 'business']
    for (const p of plans) {
      if (feature.access[p] === 'full') {
        result.upgradeHint = `${PLAN_INFO[p].name} 플랜으로 업그레이드하면 제한 없이 사용할 수 있습니다`
        break
      }
    }
  }

  return result
}

/**
 * Get minimum required plan for a feature
 */
export function getMinimumPlan(featureName: string): Plan | null {
  const feature = FEATURES[featureName]
  if (!feature) return null

  const plans: Plan[] = ['guest', 'free', 'basic', 'pro', 'business']
  for (const plan of plans) {
    if (feature.access[plan] !== 'none') {
      return plan
    }
  }
  return null
}

/**
 * Get minimum plan for full access
 */
export function getMinimumFullAccessPlan(featureName: string): Plan | null {
  const feature = FEATURES[featureName]
  if (!feature) return null

  const plans: Plan[] = ['guest', 'free', 'basic', 'pro', 'business']
  for (const plan of plans) {
    if (feature.access[plan] === 'full') {
      return plan
    }
  }
  return null
}

/**
 * Check if a plan can access a feature (any level)
 */
export function canAccessFeature(featureName: string, plan: Plan): boolean {
  return getFeatureAccess(featureName, plan).allowed
}

/**
 * Check if a plan has full access to a feature
 */
export function hasFullAccess(featureName: string, plan: Plan): boolean {
  return getFeatureAccess(featureName, plan).accessLevel === 'full'
}

/**
 * Get all features for a plan
 */
export function getAllFeaturesForPlan(plan: Plan): Record<string, FeatureAccessInfo> {
  const result: Record<string, FeatureAccessInfo> = {}
  for (const featureName of Object.keys(FEATURES)) {
    result[featureName] = getFeatureAccess(featureName, plan)
  }
  return result
}

/**
 * Get features grouped by category
 */
export function getFeaturesByCategory(): Record<string, Array<{ name: string; displayName: string; description: string }>> {
  const result: Record<string, Array<{ name: string; displayName: string; description: string }>> = {}

  for (const [category] of Object.entries(CATEGORIES)) {
    result[category] = []
  }

  for (const [name, feature] of Object.entries(FEATURES)) {
    result[feature.category].push({
      name,
      displayName: feature.displayName,
      description: feature.description
    })
  }

  return result
}

/**
 * Get badge color for a plan
 */
export function getPlanBadgeColor(plan: Plan): string {
  switch (plan) {
    case 'basic':
      return 'bg-blue-100 text-blue-700'
    case 'pro':
      return 'bg-purple-100 text-purple-700'
    case 'business':
      return 'bg-gradient-to-r from-yellow-400 to-orange-500 text-white'
    default:
      return 'bg-gray-100 text-gray-700'
  }
}

/**
 * Get lock badge for inaccessible features
 */
export function getRequiredPlanBadge(featureName: string): { plan: Plan; label: string; color: string } | null {
  const minPlan = getMinimumPlan(featureName)
  if (!minPlan || minPlan === 'guest' || minPlan === 'free') return null

  return {
    plan: minPlan,
    label: PLAN_INFO[minPlan].badge,
    color: getPlanBadgeColor(minPlan)
  }
}
