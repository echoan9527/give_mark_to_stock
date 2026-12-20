<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ScanRun } from '../types'
import { formatDateTime } from '../format'

const props = defineProps<{
  run: ScanRun | null
  title: string
  storageKey?: string
}>()

const prefKey = computed(() => `main-board-summary-collapsed:${props.storageKey || props.title}`)

function loadCollapsed() {
  try {
    return localStorage.getItem(prefKey.value) === '1'
  } catch {
    return false
  }
}

const collapsed = ref(loadCollapsed())

watch(collapsed, (val) => {
  try {
    localStorage.setItem(prefKey.value, val ? '1' : '0')
  } catch {
    // ignore storage errors
  }
})

function statusText(status: string | undefined) {
  const names: Record<string, string> = {
    running: '运行中',
    succeeded: '成功',
    failed: '失败',
    skipped: '跳过'
  }
  return status ? names[status] ?? status : '暂无'
}

function sourceText(source: string | null | undefined) {
  const names: Record<string, string> = {
    scheduled_scan: '定时扫描',
    web_manual: '网页触发',
    cli_scan: '命令行扫描',
    imported_outputs: '历史导入',
    scan: '扫描任务'
  }
  return source ? names[source] ?? source : '-'
}

function pct(active: number | null, total: number | null) {
  if (!active || !total) return '-'
  return `${((active / total) * 100).toFixed(1)}%`
}

function coverageText(run: ScanRun) {
  const active = run.active_count
  const total = run.pool_count
  if (active == null && total == null) return '-'
  if (total == null || total <= 0) {
    return `${active ?? 0}（总数未知）`
  }
  return `${active ?? 0}/${total} · ${pct(active, total)}`
}

function regime(run: ScanRun | null) {
  const value = run?.regime_controls?.regime
  return typeof value === 'string' ? value : '-'
}

function breadthText(run: ScanRun) {
  const state = run.market_state
  if (!state) return '-'
  const ma20 = typeof state.ma20_ratio === 'number' ? `${(state.ma20_ratio * 100).toFixed(1)}%` : '-'
  const ma60 = typeof state.ma60_ratio === 'number' ? `${(state.ma60_ratio * 100).toFixed(1)}%` : '-'
  if (ma20 === '-' && ma60 === '-') return '-'
  return `${ma20} / ${ma60}`
}

function slotText(run: ScanRun) {
  const controls = run.regime_controls
  if (!controls) return '-'
  const maxHoldings = typeof controls.max_holdings === 'number' ? controls.max_holdings : null
  const remaining = typeof controls.remaining_slots === 'number' ? controls.remaining_slots : null
  const current = typeof controls.current_holdings === 'number' ? controls.current_holdings : null
  if (remaining !== null && maxHoldings !== null) {
    return `${remaining}/${maxHoldings}${current !== null ? `（持仓 ${current}）` : ''}`
  }
  return maxHoldings !== null ? `上限 ${maxHoldings}` : '-'
}

function riskNote(run: ScanRun | null) {
  const note = run?.regime_controls?.risk_cooldown_note
  return typeof note === 'string' ? note : ''
}
</script>

<template>
  <section class="summary">
    <div class="summary-head">
      <div class="summary-title-group">
        <h2>{{ title }}</h2>
        <span v-if="collapsed && run" class="summary-brief">
          信号日 {{ run.signal_date || '-' }}
          · {{ regime(run) }}市
          · 宽度 {{ breadthText(run) }}
          · 剩余 {{ slotText(run) }}
          · 候选 {{ run.buy_signals?.length || 0 }}
        </span>
      </div>
      <div class="summary-head-right">
        <span class="status" :class="run?.status">{{ statusText(run?.status) }}</span>
        <button
          v-if="run"
          type="button"
          class="btn-sm summary-toggle"
          :aria-expanded="!collapsed"
          @click="collapsed = !collapsed"
        >
          {{ collapsed ? '展开 ▾' : '收起 ▴' }}
        </button>
      </div>
    </div>

    <div v-if="!run" class="empty">暂无归档批次。</div>
    <template v-else-if="!collapsed">
      <dl class="metrics">
        <div>
          <dt>执行日</dt>
          <dd :title="run.execution_date">{{ run.execution_date }}</dd>
        </div>
        <div>
          <dt>批次时间</dt>
          <dd :title="formatDateTime(run.started_at)">{{ formatDateTime(run.started_at) }}</dd>
        </div>
        <div>
          <dt>信号日</dt>
          <dd :title="run.signal_date || '-'">{{ run.signal_date || '-' }}</dd>
        </div>
        <div>
          <dt>市场环境</dt>
          <dd>{{ regime(run) }}</dd>
        </div>
        <div>
          <dt>MA20 / MA60宽度</dt>
          <dd :title="breadthText(run)">{{ breadthText(run) }}</dd>
        </div>
        <div>
          <dt>来源</dt>
          <dd>{{ sourceText(run.source) }}</dd>
        </div>
        <div>
          <dt>可用覆盖</dt>
          <dd :title="coverageText(run)">{{ coverageText(run) }}</dd>
        </div>
        <div>
          <dt>剩余可开仓</dt>
          <dd :title="slotText(run)">{{ slotText(run) }}</dd>
        </div>
        <div>
          <dt>买入候选</dt>
          <dd>{{ run.buy_signals?.length || 0 }}</dd>
        </div>
        <div>
          <dt>卖出检查</dt>
          <dd>{{ run.sell_checks?.length || 0 }}</dd>
        </div>
      </dl>
      <p v-if="riskNote(run)" class="notice">{{ riskNote(run) }}</p>
    </template>

    <p v-if="run?.error" :class="run.status === 'succeeded' ? 'warning' : 'error'">{{ run.error }}</p>
  </section>
</template>
