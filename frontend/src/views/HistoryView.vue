<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { deleteRun, exportRunUrl, fetchDates, fetchRuns } from '../api'
import type { ScanRun } from '../types'
import DataTable from '../components/DataTable.vue'
import RunSummary from '../components/RunSummary.vue'
import { formatDateTime } from '../format'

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

const dates = ref<string[]>([])
const selectedDate = ref('')
const runs = ref<ScanRun[]>([])
const selectedRunId = ref('')
const loading = ref(true)
const deleting = ref(false)
const error = ref('')
const feedback = ref('')
const tab = ref<'buy' | 'sell'>('buy')

const selectedRun = computed(() => runs.value.find((run) => run.run_id === selectedRunId.value) || null)
const buyCount = computed(() => selectedRun.value?.buy_signals?.length || 0)
const sellChecks = computed(() => selectedRun.value?.sell_checks || [])
const sellAlertCount = computed(
  () => sellChecks.value.filter((row) => row['操作建议'] === '明日开盘卖出').length
)
const currentExportUrl = computed(() =>
  selectedRun.value ? exportRunUrl(selectedRun.value.run_id, tab.value) : ''
)

function statusLabel(status: string) {
  const map: Record<string, string> = {
    succeeded: '成功',
    failed: '失败',
    running: '运行中',
    skipped: '跳过'
  }
  return map[status] ?? status
}

async function loadRunsForDate(date: string) {
  if (!date) {
    runs.value = []
    selectedRunId.value = ''
    return
  }
  loading.value = true
  error.value = ''
  try {
    const result = await fetchRuns(date)
    runs.value = result.runs
    selectedRunId.value = result.runs[0]?.run_id || ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

async function loadDates() {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchDates()
    dates.value = result.dates
    const nextDate = result.dates.includes(selectedDate.value) ? selectedDate.value : result.dates[0] || ''
    const unchanged = nextDate === selectedDate.value
    selectedDate.value = nextDate
    if (unchanged) {
      await loadRunsForDate(nextDate)
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
    loading.value = false
  }
}

async function handleDeleteRun() {
  const run = selectedRun.value
  if (!run) return
  if (!window.confirm(`确认删除批次 ${run.run_id}（${formatDateTime(run.started_at)}）？不会影响行情数据和持仓记录。`)) {
    return
  }
  deleting.value = true
  error.value = ''
  feedback.value = ''
  try {
    await deleteRun(run.run_id)
    feedback.value = `已删除批次 ${run.run_id}`
    await loadDates()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    deleting.value = false
  }
}

watch(selectedDate, (date) => {
  loadRunsForDate(date)
})

onMounted(loadDates)
</script>

<template>
  <div class="view">
    <header class="page-head">
      <div>
        <p class="eyebrow">ARCHIVE</p>
        <h2>历史归档</h2>
      </div>
      <button type="button" @click="loadDates">刷新</button>
    </header>

    <div class="filters">
      <label>
        执行日期
        <select v-model="selectedDate">
          <option value="">无归档日期</option>
          <option v-for="item in dates" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
      <label>
        批次
        <select v-model="selectedRunId">
          <option value="">无批次</option>
          <option v-for="run in runs" :key="run.run_id" :value="run.run_id">
            {{ formatDateTime(run.started_at) }} · {{ statusLabel(run.status) }}
          </option>
        </select>
      </label>
      <button
        v-if="selectedRun"
        type="button"
        class="btn-danger filter-delete-btn"
        :disabled="deleting || selectedRun.status === 'running'"
        @click="handleDeleteRun"
      >
        {{ deleting ? '删除中...' : '删除该批次' }}
      </button>
    </div>

    <p v-if="feedback" class="notice">{{ feedback }}</p>
    <p v-if="loading" class="empty">正在读取归档...</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <template v-else>
      <RunSummary :run="selectedRun" title="批次概要" />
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
        :rows="selectedRun?.buy_signals || []"
        empty-text="该批次没有买入候选。"
      />
      <DataTable
        v-else
        table-key="sell"
        :compact-columns="SELL_COMPACT_COLS"
        :rows="selectedRun?.sell_checks || []"
        empty-text="该批次没有卖出检查记录。"
      />
    </template>
  </div>
</template>
