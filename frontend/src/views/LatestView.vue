<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { exportRunUrl, fetchActiveScan, fetchLatest, triggerScan } from '../api'
import type { LatestResponse, ScanRun } from '../types'
import BreadthChart from '../components/BreadthChart.vue'
import DataTable from '../components/DataTable.vue'
import RunSummary from '../components/RunSummary.vue'

const BUY_COMPACT_COLS = [
  '代码',
  '名称',
  '买入分数',
  '收盘价',
  '次日最高可买价',
  '错过补买最高价',
  '止损参考价',
  '止盈参考价',
  '建议单票仓位',
  '剩余可开仓数'
]

const SELL_COMPACT_COLS = [
  '代码',
  '名称',
  '操作建议',
  '触发原因',
  '买入价',
  '最新收盘价',
  '当前盈亏率',
  '持仓天数',
  '近3日破位天数',
  '持仓市值',
  '止损线',
  '止盈启动线'
]

const breadthChartRef = ref<InstanceType<typeof BreadthChart> | null>(null)

const data = ref<LatestResponse | null>(null)
const activeScan = ref<ScanRun | null>(null)
const loading = ref(true)
const triggering = ref(false)
const error = ref('')
const triggerMessage = ref('')
const tab = ref<'buy' | 'sell'>('buy')
const customTargetDate = ref('')

let pollTimer: number | null = null

const buyCount = computed(() => data.value?.result?.buy_signals?.length || 0)
const sellChecks = computed(() => data.value?.result?.sell_checks || [])
const sellAlertCount = computed(
  () => sellChecks.value.filter((row) => row['操作建议'] === '明日开盘卖出').length
)

const progressPercent = computed(() => {
  const done = activeScan.value?.progress_done || 0
  const total = activeScan.value?.progress_total || 0
  if (!total) return 0
  return Math.min(100, Math.round((done / total) * 100))
})

const currentExportUrl = computed(() => {
  const runId = data.value?.result?.run_id
  return runId ? exportRunUrl(runId, tab.value) : ''
})

function stopPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPolling() {
  if (pollTimer !== null) return
  pollTimer = window.setInterval(async () => {
    try {
      const res = await fetchActiveScan()
      activeScan.value = res.active
      if (!res.active) {
        stopPolling()
        await load()
        breadthChartRef.value?.reload()
      }
    } catch {
      // ignore transient poll errors
    }
  }, 3000)
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [latestRes, activeRes] = await Promise.all([fetchLatest(), fetchActiveScan()])
    data.value = latestRes
    activeScan.value = activeRes.active
    if (activeRes.active) {
      startPolling()
    } else {
      stopPolling()
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function handleTriggerScan() {
  triggering.value = true
  error.value = ''
  triggerMessage.value = ''
  try {
    const res = await triggerScan({
      target_date: customTargetDate.value || null,
      check_calendar: false,
      force: true
    })
    triggerMessage.value = `已启动扫描任务：${res.run_id}`
    const activeRes = await fetchActiveScan()
    activeScan.value = activeRes.active
    startPolling()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    triggering.value = false
  }
}

onMounted(load)
onUnmounted(stopPolling)
</script>

<template>
  <div class="view">
    <header class="page-head">
      <div>
        <p class="eyebrow">LATEST</p>
        <h2>最新归档结果</h2>
      </div>
      <div class="head-actions">
        <input
          v-model="customTargetDate"
          type="date"
          class="date-input"
          title="可选：指定截止日期，留空则扫描最新已收盘交易日"
        />
        <button
          type="button"
          class="btn-primary"
          :disabled="triggering || Boolean(activeScan)"
          @click="handleTriggerScan"
        >
          {{ activeScan ? '扫描运行中...' : triggering ? '启动中...' : '立即扫描' }}
        </button>
        <button type="button" @click="load">刷新</button>
      </div>
    </header>

    <section v-if="activeScan" class="summary progress-card">
      <div class="summary-head">
        <h2>正在执行全量扫描（{{ activeScan.run_id }}）</h2>
        <span class="status running">运行中 · {{ progressPercent }}%</span>
      </div>
      <div class="progress-track">
        <div class="progress-bar" :style="{ width: `${progressPercent}%` }"></div>
      </div>
      <p class="progress-meta">
        {{ activeScan.progress_message || '正在同步行情数据...' }}
        <span v-if="activeScan.progress_total">
          ｜ 已完成 {{ activeScan.progress_done || 0 }}/{{ activeScan.progress_total }}
          ｜ 有效 {{ activeScan.progress_valid || 0 }}
          ｜ 跳过 {{ activeScan.progress_skipped || 0 }}
        </span>
      </p>
    </section>

    <p v-if="triggerMessage && !activeScan" class="notice">{{ triggerMessage }}</p>
    <p v-if="loading" class="empty">正在读取归档结果...</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <template v-else>
      <p v-if="data?.stale_notice" class="warning">{{ data.stale_notice }}</p>
      <RunSummary :run="data?.result || null" title="最新成功批次" />
      <RunSummary v-if="data?.recent_run?.run_id !== data?.result?.run_id" :run="data?.recent_run || null" title="最近任务状态" />

      <div class="tabs-bar">
        <div class="tabs">
          <button :class="{ active: tab === 'buy' }" type="button" @click="tab = 'buy'">
            买入候选 <span class="tab-badge">{{ buyCount }}</span>
          </button>
          <button :class="{ active: tab === 'sell' }" type="button" @click="tab = 'sell'">
            卖出检查 <span class="tab-badge">{{ sellChecks.length }}</span>
            <span v-if="sellAlertCount > 0" class="tab-badge tab-badge-alert">需卖 {{ sellAlertCount }}</span>
          </button>
        </div>
        <a v-if="currentExportUrl" class="btn-export" :href="currentExportUrl" download>导出当前 CSV</a>
      </div>

      <DataTable
        v-if="tab === 'buy'"
        table-key="buy"
        :compact-columns="BUY_COMPACT_COLS"
        :rows="data?.result?.buy_signals || []"
        empty-text="该批次没有买入候选。"
      />
      <DataTable
        v-else
        table-key="sell"
        :compact-columns="SELL_COMPACT_COLS"
        :rows="data?.result?.sell_checks || []"
        empty-text="该批次没有持仓卖出检查记录。"
      />

      <BreadthChart ref="breadthChartRef" />
    </template>
  </div>
</template>
