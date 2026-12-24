'use client'

import { useState, useEffect } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { Check, X, Sparkles, Zap, Crown, Building2, ArrowLeft, Loader2, AlertCircle, Shield, Trophy, TrendingUp, Clock, Target, Star, Users, BarChart3, Search, Swords} from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useAuthStore } from '@/lib/stores/auth'
import { getAllPlans, getMySubscription, preparePayment, type PlanInfo, type PlanType } from '@/lib/api/subscription'
import { PLAN_INFO, PLAN_LIMITS, FEATURES } from '@/lib/features/featureAccess'
import { track } from '@/lib/analytics/track'
import { startBillingAuth } from '@/lib/payment/toss'
import toast from 'react-hot-toast'

const planIcons: Record<PlanType, React.ReactNode> = {
  free: <Sparkles className="w-8 h-8 gi3d" />,
  basic: <Zap className="w-8 h-8 gi3d" />,
  pro: <Crown className="w-8 h-8 gi3d" />,
  business: <Building2 className="w-8 h-8 gi3d" />
}

const planColors: Record<PlanType, string> = {
  free: 'from-gray-400 to-gray-500',
  basic: 'from-[#3182F6] to-[#5CA3FF]',
  pro: 'from-[#0064FF] to-[#3182F6]',
  business: 'from-[#0050CC] to-[#0064FF]'
}

// 기본 플랜 데이터 (featureAccess.ts에서 가져온 Single Source of Truth)
const DEFAULT_PLANS: PlanInfo[] = (['free', 'basic', 'pro', 'business'] as const).map(planType => {
  const info = PLAN_INFO[planType]
  const limits = PLAN_LIMITS[planType]
  return {
    type: planType,
    name: info.name,
    price_monthly: info.price,
    price_yearly: info.priceYearly,
    features: {
      keyword_search_daily: limits.keywordSearchDaily,
      blog_analysis_daily: limits.blogAnalysisDaily,
      post_watch_blogs: limits.postWatchBlogs,
      citation_radar_keywords: limits.citationRadarKeywords,
      citation_radar_every_days: limits.citationRadarEveryDays,
      keyword_recommend_count: limits.keywordRecommendCount,
      near_page_keywords: limits.nearPageKeywords,
      near_page_compare_daily: limits.nearPageCompareDaily,
      visit_drop_daily: limits.visitDropDaily,
      search_results_count: limits.searchResultsCount,
      history_days: limits.historyDays,
      competitor_compare: limits.competitorCompare,
      rank_alert: limits.rankAlert,
      excel_export: limits.excelExport,
      api_access: limits.apiAccess,
      team_members: limits.teamMembers
    }
  }
})

export default function PricingPage() {
  const router = useRouter()
  const { isAuthenticated, user } = useAuthStore()
  const [plans, setPlans] = useState<PlanInfo[]>([])
  const [currentPlan, setCurrentPlan] = useState<PlanType>('free')
  const [billingCycle, setBillingCycle] = useState<'monthly' | 'yearly'>('monthly')
  const [isLoading, setIsLoading] = useState(true)
  const [processingPlan, setProcessingPlan] = useState<PlanType | null>(null)
  const [showTrialModal, setShowTrialModal] = useState(false)
  const [selectedTrialPlan, setSelectedTrialPlan] = useState<PlanType | null>(null)
  const [trialConsent, setTrialConsent] = useState(false)
  // 청약철회 제한 고지는 별도 동의여야 한다. 전자상거래법 제17조 제3항은
  // 이 사실을 쉽게 알 수 있는 곳에 표시하고 따로 동의를 받지 않으면
  // 철회 제한 자체를 무효로 본다 — 약관 동의에 묶으면 요건을 못 채운다.
  const [withdrawalConsent, setWithdrawalConsent] = useState(false)

  useEffect(() => {
    loadData()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated, user])

  const loadData = async () => {
    try {
      const plansData = await getAllPlans()
      setPlans(plansData && plansData.length > 0 ? plansData : DEFAULT_PLANS)

      if (isAuthenticated && user?.id) {
        try {
          const subscription = await getMySubscription(user.id)
          setCurrentPlan(subscription.plan_type)
        } catch (subError) {
          console.error('Failed to load subscription:', subError)
        }
      }
    } catch (error) {
      console.error('Failed to load plans:', error)
      // API 실패 시 기본 플랜 데이터 사용
      setPlans(DEFAULT_PLANS)
    } finally {
      setIsLoading(false)
    }
  }

  const handleSelectPlan = async (planType: PlanType) => {
    track('pricing_plan_click', {
      userId: user?.id,
      props: { plan: planType, cycle: billingCycle, authed: isAuthenticated },
    })

    if (!isAuthenticated) {
      toast.error('로그인이 필요합니다')
      // 여기서 되돌려보낸 사람은 대부분 안 돌아온다. '요금을 보고 마음먹은 순간'에
      // 로그인 벽을 세운 것이므로, 얼마나 자주 일어나는지는 반드시 세어야 한다.
      track('checkout_blocked_anonymous', { props: { plan: planType, cycle: billingCycle } })
      // 돌아올 자리를 실어 보낸다. 예전엔 로그인 성공이 무조건 /dashboard 였고,
      // 요금을 보고 마음먹은 사람이 거기서 요금제 화면을 잃어버렸다.
      router.push(`/login?next=${encodeURIComponent('/pricing')}`)
      return
    }

    if (planType === 'free') {
      toast('이미 무료 플랜을 사용 중입니다')
      return
    }

    if (planType === currentPlan) {
      toast('현재 사용 중인 플랜입니다')
      return
    }

    // 7일 무료 체험 동의 모달 표시
    setSelectedTrialPlan(planType)
    setTrialConsent(false)
    setWithdrawalConsent(false)
    setShowTrialModal(true)
    track('checkout_consent_open', { userId: user?.id, props: { plan: planType, cycle: billingCycle } })
  }

  /**
   * 동의하고 누르면 **그 자리에서 결제창이 열린다.**
   *
   * 예전에는 여기서 /payment 로 보냈고, 그 화면이 같은 동의와 같은 결제 버튼을
   * 한 번 더 요구했다. 결제 의사를 이미 밝힌 사람에게 "결제하고 시작하기"를
   * 눌렀는데 결제가 시작되지 않고 똑같은 화면이 또 나오는 셈이라,
   * 실측(2026-05~09)으로 그 구간을 통과해 결제까지 간 사람이 사실상 없었다.
   * /payment 는 이제 토스가 돌려보내는 결과를 받는 자리다.
   */
  const proceedWithPayment = async () => {
    if (!selectedTrialPlan || !trialConsent || !withdrawalConsent) return

    const plan = selectedTrialPlan
    setProcessingPlan(plan)
    track('checkout_start', {
      userId: user?.id,
      props: { plan, cycle: billingCycle, consent_terms: true, consent_withdrawal: true },
    })

    try {
      const paymentInfo = await preparePayment(user!.id, plan, billingCycle)

      const result = await startBillingAuth({
        userId: user!.id,
        // 서버가 준 고정 키를 그대로 쓴다 — 여기서 새로 만들면 다음 달 결제가 끊긴다.
        customerKey: paymentInfo.customer_key,
        orderId: paymentInfo.order_id,
        amount: paymentInfo.amount,
        orderName: paymentInfo.order_name,
        planType: plan,
        billingCycle,
      })

      if (result === 'cancelled') {
        // 스스로 닫은 사람을 실패 화면으로 끌고 가지 않는다. 모달만 닫고 돌려보낸다.
        setShowTrialModal(false)
        return
      }
      if (result === 'failed') {
        // 결제창이 안 뜨면 사용자는 영문을 모른다. 대체 경로를 준다.
        toast.error('결제창을 열 수 없습니다. 잠시 후 다시 시도해주세요.')
        router.push(
          `/payment?orderId=${encodeURIComponent(paymentInfo.order_id)}&amount=${paymentInfo.amount}` +
          `&orderName=${encodeURIComponent(paymentInfo.order_name)}&planType=${plan}&billingCycle=${billingCycle}`
        )
        return
      }
      setShowTrialModal(false)
    } catch (error) {
      console.error('Failed to prepare payment:', error)
      const axiosError = error as { response?: { status?: number } }
      track('payment_register_fail', {
        userId: user?.id,
        reason: 'prepare_failed',
        props: { http: axiosError.response?.status ?? 0, plan },
      })
      toast.error('결제 준비 중 오류가 발생했습니다')
    } finally {
      setProcessingPlan(null)
    }
  }

  // 동의 모달에 띄우는 금액은 **실제로 결제될 금액**이어야 한다. 서버(payment.py)는
  // 연간이면 price_yearly 를 청구하는데, 모달은 월 가격을 보여주고 있었다.
  // 서버가 내려준 플랜 값을 우선 쓰고, 없으면 featureAccess 상수로 떨어진다.
  const chargeAmountOf = (planType: PlanType) => {
    const fromServer = plans.find(p => p.type === planType)
    if (billingCycle === 'yearly') {
      return fromServer?.price_yearly ?? PLAN_INFO[planType].priceYearly
    }
    return fromServer?.price_monthly ?? PLAN_INFO[planType].price
  }
  const chargeUnit = billingCycle === 'yearly' ? '년' : '월'

  const formatPrice = (price: number) => {
    return price.toLocaleString('ko-KR')
  }

  const getFeatureValue = (value: number | boolean): string | React.ReactNode => {
    if (typeof value === 'boolean') {
      return value ? <Check className="w-5 h-5 text-green-500 gi3d" /> : <X className="w-5 h-5 text-gray-300 gi3d" />
    }
    if (value === -1) return '무제한'
    if (value === 0) return <X className="w-5 h-5 text-gray-300 gi3d" />
    return `${value}회`
  }

  if (isLoading) {
    return (
      <div className="min-h-screen bg-[#fafafa] pt-24 flex items-center justify-center">
        <div className="text-center">
          <Loader2 className="w-12 h-12 animate-spin text-[#0064FF] mx-auto mb-4" />
          <p className="text-gray-600">플랜 정보를 불러오는 중...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[#fafafa] pt-24 pb-12 px-4">
      <div className="container mx-auto max-w-7xl">
        {/* Header */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="text-center mb-12"
        >
          <h2 className="text-5xl font-bold mb-4">
            <span className="gradient-text">정기결제 요금제</span>
          </h2>
          <p className="text-xl text-gray-600 mb-4">
            블스피와 함께 블로그를 성장시키세요
          </p>
          {/* 정기결제 안내 - 토스페이먼츠 심사용 */}
          <div className="inline-flex items-center gap-2 px-4 py-2 bg-blue-50 text-[#0064FF] rounded-full text-sm mb-4">
            <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
            </svg>
            <span>월간(1개월) 또는 연간(12개월) 정기결제 서비스입니다</span>
          </div>

          {/* Billing Toggle */}
          <div className="inline-flex items-center gap-4 p-2 rounded-full bg-white shadow-lg shadow-gray-100/50">
            <button
              onClick={() => setBillingCycle('monthly')}
              className={`px-6 py-2 rounded-full font-semibold transition-all ${
                billingCycle === 'monthly'
                  ? 'bg-[#0064FF] text-white'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              월간 결제
            </button>
            <button
              onClick={() => setBillingCycle('yearly')}
              className={`px-6 py-2 rounded-full font-semibold transition-all ${
                billingCycle === 'yearly'
                  ? 'bg-[#0064FF] text-white'
                  : 'text-gray-600 hover:text-gray-900'
              }`}
            >
              연간 결제
              <span className="ml-2 text-xs bg-green-500 text-white px-2 py-0.5 rounded-full">
                20% 할인
              </span>
            </button>
          </div>
        </motion.div>

        {/*
          여기 있던 "1위 가능 키워드 미리보기" 를 내렸다. 데모 카드의
          94%·87%·78% 는 지어낸 숫자였고, 무엇보다 `/analyze` 결과 화면이
          "이 점수와 실제 SERP 순위의 상관관계는 자체 검증(n=67) ρ=0.04" 라고
          스스로 밝히고 있다. 요금제에서 순위를 약속하면 결과 화면과 충돌한다.
          관측할 수 있는 것 — 색인·노출 진단 — 으로 바꾼다.
        */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
          className="mb-12"
        >
          <div className="mx-auto mb-8 max-w-2xl text-center">
            <span className="ds-eyebrow mb-3">유료로 올리면 달라지는 것</span>
            <h2 className="ds-headline mb-3">
              한 번 보고 끝나지 않고,
              <br className="sm:hidden" /> 계속 지켜봅니다
            </h2>
            <p className="ds-lede">
              무료로도 진단은 됩니다. 유료는 <strong className="font-semibold text-gray-900">하루 횟수를 넉넉하게</strong>,
              그리고 <strong className="font-semibold text-gray-900">변화를 놓치지 않게</strong> 해 줍니다.
            </p>
          </div>

          <div className="mx-auto grid max-w-5xl gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                t: `진단 하루 ${PLAN_LIMITS.pro.blogAnalysisDaily}회`,
                d: `고치고 다시 재고, 또 고치고 다시 잽니다. 무료 하루 ${PLAN_LIMITS.free.blogAnalysisDaily}회 제한에 막히지 않습니다(Pro 기준).`,
              },
              {
                t: '안 잡히는 글 목록',
                d: '색인률 숫자에서 끝나지 않고, 검색에 안 나오는 글을 하나씩 짚어 줍니다.',
              },
              {
                t: '순위 추적 & 알림',
                d: '지켜보던 키워드가 밀리면 알려 줍니다. 매일 직접 검색해 볼 필요가 없습니다(Pro 이상).',
              },
              {
                t: 'AI 인용 레이더',
                d: '네이버 AI 브리핑에 인용되던 글이 출처에서 빠지면 알려 줍니다(베이직 이상).',
              },
            ].map((c) => (
              <div key={c.t} className="ds-panel p-6">
                <h3 className="mb-2 text-[17px] font-bold leading-snug text-gray-900">{c.t}</h3>
                <p className="text-[14px] leading-relaxed text-gray-600">{c.d}</p>
              </div>
            ))}
          </div>

          <p className="ds-caption mt-6 text-center">
            7일 이내 미사용 시 전액 환불 · 클릭 한 번으로 해지 · 위약금 없음
          </p>
        </motion.div>


        {/* P1: 사회적 증거 섹션 */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
          className="glass-3d p-8 mb-12"
        >
          <h2 className="text-2xl font-bold text-center mb-8">Pro 플랜 주요 기능</h2>

          {/* 기능 수치 */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
            <div className="text-center p-4 rounded-2xl bg-white border border-blue-100">
              <div className="text-3xl md:text-4xl font-black text-[#0064FF] mb-1">6개</div>
              <p className="text-xs md:text-sm text-gray-600">실측<br/>노출 신호</p>
            </div>
            <div className="text-center p-4 rounded-2xl bg-white border border-green-100">
              <div className="text-3xl md:text-4xl font-black text-green-600 mb-1">{PLAN_LIMITS.pro.blogAnalysisDaily}회</div>
              <p className="text-xs md:text-sm text-gray-600">일일<br/>블로그 진단</p>
            </div>
            <div className="text-center p-4 rounded-2xl bg-white border border-purple-100">
              <div className="text-3xl md:text-4xl font-black text-purple-600 mb-1">{PLAN_LIMITS.pro.keywordSearchDaily}회</div>
              <p className="text-xs md:text-sm text-gray-600">일일<br/>키워드 검색</p>
            </div>
            <div className="text-center p-4 rounded-2xl bg-white border border-amber-100">
              <div className="text-3xl md:text-4xl font-black text-amber-600 mb-1">90일</div>
              <p className="text-xs md:text-sm text-gray-600">히스토리 저장<br/>트렌드 분석</p>
            </div>
          </div>

          {/* 활용 시나리오 */}
          <p className="text-xs text-gray-500 text-center mb-4">* 서비스 활용 시나리오 예시이며, 실제 사용자 후기가 아닙니다</p>
          <div className="grid md:grid-cols-3 gap-4">
            {[
              {
                name: '맛집 블로거',
                level: '활용 예시',
                content: '검색에 안 잡히던 글을 목록으로 확인하고, 고친 뒤 다시 재볼 수 있어요.',
                highlight: '키워드 전략 최적화'
              },
              {
                name: '육아 블로거',
                level: '활용 예시',
                content: '블로그 레벨에 맞는 키워드를 추천받아 효율적으로 콘텐츠를 기획할 수 있어요.',
                highlight: '맞춤 키워드 추천'
              },
              {
                name: 'IT 블로거',
                level: '활용 예시',
                content: '경쟁도 분석으로 승산 있는 키워드를 선별하여 시간을 절약할 수 있어요.',
                highlight: '경쟁도 데이터 분석'
              }
            ].map((review, index) => (
              <div key={index} className="p-4 bg-white rounded-2xl border border-gray-200">
                <div className="flex items-center gap-2 mb-3">
                  <div className="w-10 h-10 rounded-full bg-gradient-to-r from-[#0064FF] to-[#3182F6] flex items-center justify-center text-white font-bold text-sm">
                    {review.name.charAt(0)}
                  </div>
                  <div>
                    <p className="font-semibold text-gray-900 text-sm">{review.name}</p>
                    <p className="text-xs text-gray-500">{review.level}</p>
                  </div>
                </div>
                <p className="text-sm text-gray-600 mb-3 leading-relaxed">"{review.content}"</p>
                <div className="px-3 py-2 bg-blue-50 text-blue-700 rounded-lg text-xs font-medium text-center">
                  {review.highlight}
                </div>
              </div>
            ))}
          </div>
        </motion.div>

        {/* Plans Grid */}
        <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6 mb-16">
          {plans.map((plan, index) => {
            const isCurrentPlan = plan.type === currentPlan
            const isPro = plan.type === 'pro'
            const price = billingCycle === 'yearly' ? plan.price_yearly : plan.price_monthly
            const monthlyPrice = billingCycle === 'yearly'
              ? Math.round(plan.price_yearly / 12)
              : plan.price_monthly

            return (
              <motion.div
                key={plan.type}
                data-plan={plan.type}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: index * 0.1 }}
                className={`relative glass-3d p-6  transition-transform ${
                  isPro ? 'ring-2 ring-[#0064FF] shadow-2xl md:scale-105' : ''
                } ${isCurrentPlan ? 'ring-2 ring-green-500' : ''}`}
              >
                {/* P1: Pro 플랜 강조 배지 개선 */}
                {isPro && (
                  <div className="absolute -top-5 left-1/2 transform -translate-x-1/2">
                    <span className="px-6 py-2 bg-gradient-to-r from-[#0064FF] to-blue-500 text-white text-sm font-bold rounded-full shadow-lg flex items-center gap-1">
                      <Star className="w-4 h-4 fill-yellow-300 text-yellow-300 gi3d" />
                      가장 인기 · 추천
                    </span>
                  </div>
                )}

                {isCurrentPlan && (
                  <div className="absolute -top-4 right-4">
                    <span className="px-4 py-1 bg-green-500 text-white text-sm font-bold rounded-full">
                      현재 플랜
                    </span>
                  </div>
                )}

                {/* Plan Header */}
                <div className="text-center mb-6">
                  <div className={`inline-flex p-4 rounded-2xl bg-gradient-to-br ${planColors[plan.type]} text-white mb-4`}>
                    {planIcons[plan.type]}
                  </div>
                  <h3 className="text-2xl font-bold">{plan.name}</h3>
                </div>

                {/* Price */}
                <div className="text-center mb-6">
                  {plan.price_monthly === 0 ? (
                    <div className="text-4xl font-bold">무료</div>
                  ) : (
                    <>
                      <div className="text-4xl font-bold">
                        {formatPrice(monthlyPrice)}
                        <span className="text-lg text-gray-500 font-normal">/월</span>
                      </div>
                      {billingCycle === 'yearly' && (
                        <div className="text-sm text-gray-500 mt-1">
                          연 {formatPrice(price)}원 (월 환산)
                        </div>
                      )}
                      {/*
                        Baymard 이탈 사유 1위가 '결제 단계에서 예상 못 한 추가 비용'(40%)이다.
                        실제로 카드에 청구되는 금액이 이 숫자 그대로이므로 총액임을 여기서 밝힌다
                        — 결제창에서 처음 알게 되면 그 자리가 이탈 지점이 된다.
                      */}
                      <div className="text-xs text-gray-400 mt-1">부가세 포함</div>
                    </>
                  )}
                </div>

                {/* Features */}
                <ul className="space-y-3 mb-6">
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      키워드 검색 {plan.features.keyword_search_daily === -1 ? '무제한' : `${plan.features.keyword_search_daily}회/일`}
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      블로그 분석 {plan.features.blog_analysis_daily === -1 ? '무제한' : `${plan.features.blog_analysis_daily}회/일`}
                    </span>
                  </li>
                  {/* 감시는 '횟수'가 아니라 '계속 봐주는 것'이라 이 표에서 성격이 다르다.
                      횟수만 파는 플랜에서 유일하게 반복 가치를 가진 항목이므로 분석 바로 뒤에 둔다. */}
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      새 글 감시{' '}
                      {plan.features.post_watch_blogs === -1
                        ? '무제한'
                        : `블로그 ${plan.features.post_watch_blogs ?? 1}개`}
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    {plan.features.citation_radar_keywords ? (
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    ) : (
                      <X className="w-5 h-5 text-gray-300 flex-shrink-0 gi3d" />
                    )}
                    <span className={`text-sm ${plan.features.citation_radar_keywords ? '' : 'text-gray-400'}`}>
                      AI 인용 알림
                      {plan.features.citation_radar_keywords
                        ? ` 키워드 ${plan.features.citation_radar_keywords}개 · ${
                            plan.features.citation_radar_every_days === 1 ? '매일' : '매주'
                          }`
                        : ''}
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      맞춤 키워드 추천 한 번에 {plan.features.keyword_recommend_count ?? 3}개
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      상위 글과 비교 하루 {plan.features.near_page_compare_daily ?? 1}회
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      방문자 급락 진단 하루 {plan.features.visit_drop_daily ?? 1}회
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    <span className="text-sm">
                      검색 결과 {plan.features.search_results_count}개
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    {plan.features.history_days > 0 || plan.features.history_days === -1 ? (
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    ) : (
                      <X className="w-5 h-5 text-gray-300 flex-shrink-0 gi3d" />
                    )}
                    <span className={`text-sm ${plan.features.history_days === 0 ? 'text-gray-400' : ''}`}>
                      히스토리 {plan.features.history_days === -1 ? '무제한' : plan.features.history_days === 0 ? '미제공' : `${plan.features.history_days}일`}
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    {plan.features.rank_alert ? (
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    ) : (
                      <X className="w-5 h-5 text-gray-300 flex-shrink-0 gi3d" />
                    )}
                    <span className={`text-sm ${!plan.features.rank_alert ? 'text-gray-400' : ''}`}>
                      순위 알림
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    {plan.features.excel_export ? (
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    ) : (
                      <X className="w-5 h-5 text-gray-300 flex-shrink-0 gi3d" />
                    )}
                    <span className={`text-sm ${!plan.features.excel_export ? 'text-gray-400' : ''}`}>
                      엑셀 내보내기
                    </span>
                  </li>
                  <li className="flex items-center gap-3">
                    {plan.features.api_access ? (
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                    ) : (
                      <X className="w-5 h-5 text-gray-300 flex-shrink-0 gi3d" />
                    )}
                    <span className={`text-sm ${!plan.features.api_access ? 'text-gray-400' : ''}`}>
                      API 접근
                    </span>
                  </li>
                  {plan.type === 'business' && (
                    // 업체용의 핵심 — 매출이 나온 고객(블로그 여러 개 운영)이 실제로 겪는 문제
                    <li className="flex items-center gap-3">
                      <Check className="w-5 h-5 text-green-500 flex-shrink-0 gi3d" />
                      <span className="text-sm font-semibold text-[#0064FF]">
                        내 블로그끼리 겹치는 글 진단 (전체)
                      </span>
                    </li>
                  )}
                </ul>

                {/* CTA Button */}
                <button
                  onClick={() => handleSelectPlan(plan.type)}
                  disabled={isCurrentPlan || processingPlan !== null}
                  className={`w-full py-3 rounded-xl font-semibold transition-all ${
                    isCurrentPlan
                      ? 'bg-gray-200 text-gray-500 cursor-not-allowed'
                      : isPro
                      ? 'bg-[#0064FF] text-white hover:shadow-lg shadow-lg shadow-[#0064FF]/15'
                      : 'bg-gray-900 text-white hover:bg-gray-800'
                  } disabled:opacity-50`}
                >
                  {processingPlan === plan.type ? (
                    <span className="flex items-center justify-center gap-2">
                      <Loader2 className="w-5 h-5 animate-spin" />
                      처리 중...
                    </span>
                  ) : isCurrentPlan ? (
                    '현재 플랜'
                  ) : plan.type === 'free' ? (
                    '무료 시작'
                  ) : (
                    <span className="flex flex-col">
                      <span>월 {formatPrice(monthlyPrice)}원으로 시작</span>
                      <span className="text-xs opacity-80">7일 내 전액 환불 보장</span>
                    </span>
                  )}
                </button>
              </motion.div>
            )
          })}
        </div>

        {/* Pro 플랜 핵심 기능 */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.45 }}
          className="rounded-3xl p-8 bg-gradient-to-br from-emerald-50 to-teal-50 border border-emerald-200/50 shadow-xl mb-12"
        >
          <h2 className="text-2xl font-bold text-center mb-2">Pro 플랜으로 할 수 있는 것</h2>
          <p className="text-center text-gray-600 mb-8">데이터 기반 블로그 성장 전략을 세워보세요</p>

          {/* 핵심 기능 카드 */}
          <div className="grid md:grid-cols-3 gap-6 mb-8">
            {/* 기능 1: 키워드 경쟁도 분석 */}
            <div className="bg-white rounded-2xl p-6 border border-emerald-100 shadow-sm">
              <div className="flex items-center gap-3 mb-4">
                <Search className="w-6 h-6 w-12 h-12 rounded-full bg-blue-100 flex items-center justify-center gi3d" strokeWidth={1.75} />
                <div>
                  <div className="font-bold text-gray-900">경쟁도 분석</div>
                  <div className="text-xs text-gray-500">일 {PLAN_LIMITS.pro.keywordSearchDaily}회 검색</div>
                </div>
              </div>
              <div className="space-y-3 mb-4">
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">실측 노출 신호</span>
                  <span className="text-[#0064FF] font-bold">6개</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">검색 결과</span>
                  <span className="text-[#0064FF] font-bold">{PLAN_LIMITS.pro.searchResultsCount}개</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">히스토리 저장</span>
                  <span className="text-[#0064FF] font-bold">90일</span>
                </div>
              </div>
              <div className="bg-blue-50 rounded-xl p-3 text-sm text-[#0064FF]">
                내 레벨로 경쟁 가능한 키워드를<br/>데이터로 확인하세요
              </div>
            </div>

            {/* 기능 2: 순위 추적 */}
            <div className="bg-white rounded-2xl p-6 border border-emerald-100 shadow-sm">
              <div className="flex items-center gap-3 mb-4">
                <BarChart3 className="w-6 h-6 w-12 h-12 rounded-full bg-orange-100 flex items-center justify-center gi3d" strokeWidth={1.75} />
                <div>
                  <div className="font-bold text-gray-900">순위 추적</div>
                  <div className="text-xs text-gray-500">실시간 모니터링</div>
                </div>
              </div>
              <div className="space-y-3 mb-4">
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">블로그탭 순위</span>
                  <span className="text-orange-600 font-bold">실시간</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">VIEW탭 순위</span>
                  <span className="text-orange-600 font-bold">실시간</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">순위 알림</span>
                  <Check className="w-5 h-5 text-green-500 gi3d" />
                </div>
              </div>
              <div className="bg-orange-50 rounded-xl p-3 text-sm text-orange-700">
                내 포스트의 검색 순위 변화를<br/>실시간으로 추적하세요
              </div>
            </div>

            {/* 기능 3: 경쟁사 비교 */}
            <div className="bg-white rounded-2xl p-6 border border-emerald-100 shadow-sm">
              <div className="flex items-center gap-3 mb-4">
                <div className="w-12 h-12 rounded-full bg-purple-100 flex items-center justify-center"><Swords className="w-6 h-6 text-purple-600 gi3d" strokeWidth={1.75} /></div>
                <div>
                  <div className="font-bold text-gray-900">경쟁사 비교</div>
                  <div className="text-xs text-gray-500">최대 {PLAN_LIMITS.pro.competitorCompare}개 블로그</div>
                </div>
              </div>
              <div className="space-y-3 mb-4">
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">비교 가능</span>
                  <span className="text-purple-600 font-bold">{PLAN_LIMITS.pro.competitorCompare}개</span>
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">엑셀 내보내기</span>
                  <Check className="w-5 h-5 text-green-500 gi3d" />
                </div>
                <div className="flex justify-between items-center">
                  <span className="text-sm text-gray-600">팀 멤버</span>
                  <span className="text-purple-600 font-bold">{PLAN_LIMITS.pro.teamMembers}명</span>
                </div>
              </div>
              <div className="bg-purple-50 rounded-xl p-3 text-sm text-purple-700">
                상위 블로거들과 내 블로그를<br/>직접 비교 분석하세요
              </div>
            </div>
          </div>

          {/* 기능 요약 */}
          <div className="bg-white rounded-2xl p-6 border border-emerald-200">
            <h3 className="font-bold text-center mb-4">Pro 플랜 핵심 가치</h3>
            <div className="grid md:grid-cols-4 gap-4 text-center">
              <div className="p-4 bg-gray-50 rounded-xl">
                <div className="text-2xl font-bold text-gray-900">6개</div>
                <div className="text-xs text-gray-500">실측 노출 신호</div>
              </div>
              <div className="p-4 bg-blue-50 rounded-xl">
                <div className="text-2xl font-bold text-blue-600">{PLAN_LIMITS.pro.keywordSearchDaily}회/일</div>
                <div className="text-xs text-gray-500">키워드 검색</div>
              </div>
              <div className="p-4 bg-green-50 rounded-xl">
                <div className="text-2xl font-bold text-green-600">실시간</div>
                <div className="text-xs text-gray-500">순위 알림</div>
              </div>
              <div className="p-4 bg-purple-50 rounded-xl">
                <div className="text-2xl font-bold text-purple-600">90일</div>
                <div className="text-xs text-gray-500">히스토리 저장</div>
              </div>
            </div>
            <p className="text-xs text-gray-500 text-center mt-4">
              * 블로그 성장은 콘텐츠 품질, 포스팅 빈도, 키워드 전략 등 다양한 요소에 따라 달라집니다.<br/>
              블스피는 데이터 기반 인사이트를 제공하며, 특정 수익이나 방문자 수를 보장하지 않습니다.
            </p>
          </div>
        </motion.div>

        {/* Features Comparison */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.5 }}
          className="glass-3d p-8 "
        >
          <h2 className="text-2xl font-bold text-center mb-8">기능 비교</h2>

          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200">
                  <th className="text-left py-4 px-4">기능</th>
                  {plans.map(plan => (
                    <th key={plan.type} className="text-center py-4 px-4">
                      {plan.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-gray-100">
                  <td className="py-4 px-4 font-medium">일일 키워드 검색</td>
                  {plans.map(plan => (
                    <td key={plan.type} className="text-center py-4 px-4">
                      {plan.features.keyword_search_daily === -1 ? '무제한' : `${plan.features.keyword_search_daily}회`}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-gray-100">
                  <td className="py-4 px-4 font-medium">일일 블로그 분석</td>
                  {plans.map(plan => (
                    <td key={plan.type} className="text-center py-4 px-4">
                      {plan.features.blog_analysis_daily === -1 ? '무제한' : `${plan.features.blog_analysis_daily}회`}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-gray-100">
                  <td className="py-4 px-4 font-medium">순위 알림</td>
                  {plans.map(plan => (
                    <td key={plan.type} className="text-center py-4 px-4">
                      {getFeatureValue(plan.features.rank_alert)}
                    </td>
                  ))}
                </tr>
                <tr className="border-b border-gray-100">
                  <td className="py-4 px-4 font-medium">엑셀 내보내기</td>
                  {plans.map(plan => (
                    <td key={plan.type} className="text-center py-4 px-4">
                      {getFeatureValue(plan.features.excel_export)}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="py-4 px-4 font-medium">API 접근</td>
                  {plans.map(plan => (
                    <td key={plan.type} className="text-center py-4 px-4">
                      {getFeatureValue(plan.features.api_access)}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>

          {/* 핵심 도구 상세 비교 - featureAccess.ts에서 동적 생성 */}
          <h3 className="text-xl font-bold text-center mt-12 mb-6">핵심 도구</h3>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-200 bg-gray-50">
                  <th className="text-left py-3 px-4">도구</th>
                  <th className="text-center py-3 px-4">무료</th>
                  <th className="text-center py-3 px-4">베이직</th>
                  <th className="text-center py-3 px-4">프로</th>
                  <th className="text-center py-3 px-4">업체용</th>
                </tr>
              </thead>
              <tbody>
                {/* 콘텐츠 제작 */}
                <tr className="bg-green-50"><td colSpan={5} className="py-2 px-4 font-bold text-green-700">콘텐츠 제작</td></tr>
                {Object.entries(FEATURES)
                  .filter(([, f]) => f.category === 'content')
                  .map(([key, feature]) => {
                    const getAccessLabel = (level: string) => {
                      if (level === 'none') return <span className="text-gray-300">✕</span>
                      if (level === 'limited') return '제한'
                      return '무제한'
                    }
                    return (
                      <tr key={key} className="border-b border-gray-100">
                        <td className="py-3 px-4">{feature.displayName}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.free)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.basic)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.pro)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.business)}</td>
                      </tr>
                    )
                  })}

                {/* 분석 & 추적 */}
                <tr className="bg-blue-50"><td colSpan={5} className="py-2 px-4 font-bold text-blue-700">분석 & 추적</td></tr>
                {Object.entries(FEATURES)
                  .filter(([, f]) => f.category === 'analysis')
                  .map(([key, feature]) => {
                    const getAccessLabel = (level: string) => {
                      if (level === 'none') return <span className="text-gray-300">✕</span>
                      if (level === 'limited') return '제한'
                      return '무제한'
                    }
                    return (
                      <tr key={key} className="border-b border-gray-100">
                        <td className="py-3 px-4">{feature.displayName}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.free)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.basic)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.pro)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.business)}</td>
                      </tr>
                    )
                  })}

                {/* 프리미엄 전용 */}
                <tr className="bg-purple-50"><td colSpan={5} className="py-2 px-4 font-bold text-[#0064FF]">프리미엄 전용</td></tr>
                {Object.entries(FEATURES)
                  .filter(([, f]) => f.category === 'premium')
                  .map(([key, feature]) => {
                    const getAccessLabel = (level: string) => {
                      if (level === 'none') return <span className="text-gray-300">✕</span>
                      if (level === 'limited') return '제한'
                      return '무제한'
                    }
                    return (
                      <tr key={key} className="border-b border-gray-100">
                        <td className="py-3 px-4">{feature.displayName}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.free)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.basic)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.pro)}</td>
                        <td className="text-center py-3 px-4">{getAccessLabel(feature.access.business)}</td>
                      </tr>
                    )
                  })}
              </tbody>
            </table>
          </div>
        </motion.div>

        {/* 정기결제 상세 안내 - 토스페이먼츠 심사용 */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.55 }}
          className="mt-12 glass rounded-3xl p-8"
        >
          <h2 className="text-2xl font-bold text-center mb-6">정기결제 서비스 안내</h2>
          <div className="grid md:grid-cols-3 gap-6">
            <div className="text-center p-4">
              <div className="w-12 h-12 bg-blue-50 rounded-full flex items-center justify-center mx-auto mb-3">
                <svg className="w-6 h-6 text-[#0064FF]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z" />
                </svg>
              </div>
              <h3 className="font-bold mb-2">서비스 제공 기간</h3>
              <p className="text-sm text-gray-600">
                <strong>월간 결제:</strong> 결제일로부터 1개월(30일)<br/>
                <strong>연간 결제:</strong> 결제일로부터 12개월(365일)
              </p>
            </div>
            <div className="text-center p-4">
              <div className="w-12 h-12 bg-blue-100 rounded-full flex items-center justify-center mx-auto mb-3">
                <svg className="w-6 h-6 text-blue-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
                </svg>
              </div>
              <h3 className="font-bold mb-2">한 클릭 해지</h3>
              <p className="text-sm text-gray-600">
                마이페이지에서 클릭 한 번으로 해지<br/>
                <span className="text-green-600 font-medium">전화 상담 없이 즉시 처리</span>
              </p>
            </div>
            <div className="text-center p-4">
              <div className="w-12 h-12 bg-green-100 rounded-full flex items-center justify-center mx-auto mb-3">
                <svg className="w-6 h-6 text-green-600" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
              </div>
              <h3 className="font-bold mb-2">환불 정책</h3>
              <p className="text-sm text-gray-600">
                7일 이내 전액 환불<br/>
                이후 남은 기간 일할 계산 환불<br/>
                <span className="text-xs text-gray-500">(예: 15일 사용 시 50% 환불)</span><br/>
                <Link href="/refund-policy" className="text-[#0064FF] hover:underline transition-colors">
                  자세한 환불정책 보기 →
                </Link>
              </p>
            </div>
          </div>
        </motion.div>

        {/* FAQ */}
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.6 }}
          className="mt-16 text-center"
        >
          <h2 className="text-2xl font-bold mb-4">자주 묻는 질문</h2>
          <p className="text-gray-600 mb-8">
            궁금한 점이 있으시면 언제든 문의해주세요
          </p>

          <div className="grid md:grid-cols-2 gap-6 text-left max-w-4xl mx-auto">
            <div className="glass-3d p-6">
              <h3 className="font-bold mb-2">정기결제는 어떻게 작동하나요?</h3>
              <p className="text-gray-600 text-sm">
                월간 결제 시 매월 같은 날짜에, 연간 결제 시 1년 후 같은 날짜에
                등록된 결제수단으로 자동 결제됩니다.<br/>
                <strong className="text-green-600">마이페이지에서 클릭 한 번으로 즉시 해지</strong> 가능합니다.
              </p>
            </div>
            <div className="glass-3d p-6">
              <h3 className="font-bold mb-2">환불 정책은 어떻게 되나요?</h3>
              <p className="text-gray-600 text-sm">
                <strong>7일 이내:</strong> 서비스 미사용 시 전액 환불<br/>
                <strong>7일 이후:</strong> 남은 기간 일할 계산 환불<br/>
                <span className="text-xs text-gray-500">
                  (예: Pro 월간 19,900원, 15일 사용 후 해지 → 9,950원 환불)
                </span><br/>
                <Link href="/refund-policy" className="text-[#0064FF] hover:underline transition-colors">
                  자세히 보기
                </Link>
              </p>
            </div>
            <div className="glass-3d p-6">
              <h3 className="font-bold mb-2">언제든 플랜을 변경할 수 있나요?</h3>
              <p className="text-gray-600 text-sm">
                네, 언제든 업그레이드하거나 다운그레이드할 수 있습니다.
                업그레이드 시 즉시 적용되며, 다운그레이드는 현재 결제 기간 종료 후 적용됩니다.
              </p>
            </div>
            <div className="glass-3d p-6">
              <h3 className="font-bold mb-2">결제 수단은 무엇이 있나요?</h3>
              <p className="text-gray-600 text-sm">
                신용카드와 체크카드를 지원합니다.
              </p>
            </div>
          </div>
        </motion.div>

        {/* 하단 링크 */}
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.7 }}
          className="mt-12 text-center text-sm text-gray-500"
        >
          <div className="flex justify-center gap-4 flex-wrap">
            <Link href="/terms" className="hover:text-[#0064FF]">이용약관</Link>
            <span>|</span>
            <Link href="/refund-policy" className="hover:text-[#0064FF]">환불정책</Link>
            <span>|</span>
            <a href="mailto:lhs0609c@naver.com" className="hover:text-[#0064FF]">문의하기</a>
          </div>
        </motion.div>
      </div>

      {/* 7일 무료 체험 동의 모달 */}
      <AnimatePresence>
        {showTrialModal && selectedTrialPlan && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 bg-black/50 flex items-start sm:items-center justify-center z-50 p-4 overflow-y-auto"
            onClick={() => setShowTrialModal(false)}
          >
            <motion.div
              initial={{ scale: 0.9, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 0.9, opacity: 0 }}
              className="bg-white rounded-3xl p-6 sm:p-8 max-w-md w-full shadow-2xl my-4 sm:my-0"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="text-center mb-6">
                <div className="w-16 h-16 rounded-full bg-[#0064FF]/10 flex items-center justify-center mx-auto mb-4">
                  <Crown className="w-8 h-8 text-[#0064FF] gi3d" />
                </div>
                <h3 className="text-2xl font-bold text-gray-900 mb-2">
                  {PLAN_INFO[selectedTrialPlan].name} 플랜 시작하기
                </h3>
                <p className="text-gray-600">
                  7일 이내 미사용 시 100% 환불해드립니다
                </p>
              </div>

              {/* 체험 안내 - 신뢰도 강화 */}
              <div className="bg-green-50 rounded-2xl p-4 mb-6 border border-green-200">
                <div className="flex items-start gap-3 mb-3">
                  <Shield className="w-5 h-5 text-green-600 flex-shrink-0 mt-0.5 gi3d" />
                  <div className="text-sm">
                    <p className="font-semibold text-green-800 mb-1">한 클릭으로 언제든 해지</p>
                    <p className="text-green-700">
                      마이페이지에서 <strong>클릭 한 번</strong>으로 바로 해지됩니다.<br/>
                      전화나 상담 없이 즉시 처리!
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-3">
                  <Check className="w-5 h-5 text-green-600 flex-shrink-0 mt-0.5 gi3d" />
                  <div className="text-sm">
                    <p className="font-semibold text-green-800 mb-1">7일 이내 전액 환불</p>
                    <p className="text-green-700">
                      결제 후 7일 이내 서비스 미사용 시 <strong>100% 환불</strong> · 이후엔 남은 기간 일할 계산 환불
                    </p>
                  </div>
                </div>
              </div>

              {/* 체험 일정 */}
              <div className="bg-gray-50 rounded-xl p-4 mb-6">
                <div className="flex justify-between items-center text-sm">
                  <span className="text-gray-600">오늘 결제 금액</span>
                  <span className="font-medium">
                    {chargeAmountOf(selectedTrialPlan).toLocaleString()}원/{chargeUnit} <span className="text-gray-500 font-normal">(부가세 포함)</span>
                  </span>
                </div>
                <div className="flex justify-between items-center text-sm mt-2">
                  <span className="text-gray-600">전액 환불 가능 기한</span>
                  <span className="font-medium">결제일로부터 7일</span>
                </div>
                <div className="flex justify-between items-center text-sm mt-2">
                  <span className="text-gray-600">다음 결제일</span>
                  <span className="font-medium text-[#0064FF]">{billingCycle === 'yearly' ? '1년 후' : '한 달 후'} 같은 날짜</span>
                </div>
              </div>

              {/* P1: 동의 체크박스 - UX 개선 */}
              <label className={`flex items-start gap-3 mb-6 cursor-pointer p-4 rounded-xl border-2 transition-all ${
                trialConsent ? 'bg-blue-50 border-[#0064FF]' : 'bg-gray-50 border-gray-200 hover:border-gray-300'
              }`}>
                <input
                  type="checkbox"
                  checked={trialConsent}
                  onChange={(e) => setTrialConsent(e.target.checked)}
                  className="w-5 h-5 rounded border-gray-300 text-[#0064FF] focus:ring-[#0064FF] mt-0.5 flex-shrink-0"
                />
                <span className="text-sm text-gray-700">
                  <strong>이용약관 및 환불정책에 동의합니다</strong>
                  <br/>
                  <span className="text-xs text-gray-500 mt-1 block">
                    지금 {chargeAmountOf(selectedTrialPlan).toLocaleString()}원({billingCycle === 'yearly' ? '1년' : '1개월'}분)이 결제되며 이후 {billingCycle === 'yearly' ? '매년' : '매월'} 자동 갱신됩니다. 7일 이내 미사용 시 전액 환불되고, 언제든 마이페이지에서 클릭 한 번으로 해지할 수 있습니다.
                    <Link href="/terms" className="text-[#0064FF] hover:underline ml-1">
                      전문 보기
                    </Link>
                  </span>
                </span>
              </label>

              {/* 청약철회 제한 고지 — 전자상거래법 제17조 제3항상 **별도 동의**여야 한다.
                  약관 동의에 묶어두면 철회 제한이 무효가 될 수 있다. */}
              <label className={`flex items-start gap-3 mb-6 cursor-pointer p-4 rounded-xl border-2 transition-all ${
                withdrawalConsent ? 'bg-blue-50 border-[#0064FF]' : 'bg-gray-50 border-gray-200 hover:border-gray-300'
              }`}>
                <input
                  type="checkbox"
                  checked={withdrawalConsent}
                  onChange={(e) => setWithdrawalConsent(e.target.checked)}
                  className="w-5 h-5 rounded border-gray-300 text-[#0064FF] focus:ring-[#0064FF] mt-0.5 flex-shrink-0"
                />
                <span className="text-sm text-gray-700">
                  <strong>서비스 이용을 시작하면 청약철회가 제한됨에 동의합니다</strong>
                  <br/>
                  <span className="text-xs text-gray-500 mt-1 block">
                    디지털 콘텐츠는 제공이 시작되면 법정 청약철회가 제한됩니다(전자상거래법 제17조 제2항).
                    다만 <strong className="text-gray-700">7일 이내 서비스를 사용하지 않았다면 전액 환불</strong>해
                    드리며, 이후에도 남은 기간은 일할 계산해 환불합니다.
                    <Link href="/refund-policy" className="text-[#0064FF] hover:underline ml-1">
                      환불정책 보기
                    </Link>
                  </span>
                </span>
              </label>

              {/* P1: 버튼 - UX 개선 */}
              <div className="space-y-3">
                <button
                  onClick={proceedWithPayment}
                  disabled={!trialConsent || !withdrawalConsent || processingPlan !== null}
                  className="w-full py-4 bg-[#0064FF] text-white font-bold rounded-xl hover:shadow-lg shadow-lg shadow-[#0064FF]/25 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:shadow-none"
                >
                  {processingPlan ? (
                    <span className="flex items-center justify-center gap-2">
                      <Loader2 className="w-5 h-5 animate-spin" />
                      처리 중...
                    </span>
                  ) : (
                    `${chargeAmountOf(selectedTrialPlan).toLocaleString()}원/${chargeUnit} 결제하고 시작하기`
                  )}
                </button>

                {/* 버튼을 누르면 무슨 일이 생기는지 미리 말해준다 —
                    결제창이 갑자기 뜨면 사람은 일단 닫는다. */}
                {!processingPlan && (
                  <p className="text-center text-xs text-gray-500">
                    누르면 토스페이먼츠 카드 등록창이 열립니다
                  </p>
                )}

                {/* 신뢰 배지 */}
                {!processingPlan && (
                  <div className="text-center text-xs text-gray-500 flex items-center justify-center gap-2">
                    <Shield className="w-3 h-3 gi3d" />
                    <span>7일 내 전액 환불 · 위약금 0원 · 클릭 한 번으로 해지</span>
                  </div>
                )}

                <button
                  onClick={() => setShowTrialModal(false)}
                  className="w-full py-3 text-gray-600 hover:text-gray-900 font-medium transition-colors bg-gray-50 rounded-xl hover:bg-gray-100"
                >
                  나중에 할게요
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
