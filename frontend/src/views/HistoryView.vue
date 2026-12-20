<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { exportRunUrl, fetchDates, fetchRuns } from '../api'
import type { ScanRun } from '../types'
import DataTable from '../components/DataTable.vue'
import RunSummary from '../components/RunSummary.vue'
import { formatDateTime } from '../format'

const dates = ref<string[]>([])
const selectedDate = ref('')
const runs = ref<ScanRun[]>([])
const selectedRunId = ref('')
const loading = ref(true)
const error = ref('')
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

async function loadDates() {
  loading.value = true
  error.value = ''
  try {
    const result = await fetchDates()
    dates.value = result.dates
    selectedDate.value = result.dates[0] || ''
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

watch(selectedDate, async (date) => {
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
            {{ formatDateTime(run.started_at) }}
          </option>
        </select>
      </label>
    </div>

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
      <DataTable v-if="tab === 'buy'" :rows="selectedRun?.buy_signals || []" empty-text="该批次没有买入候选。" />
      <DataTable v-else :rows="selectedRun?.sell_checks || []" empty-text="该批次没有卖出检查记录。" />
    </template>
  </div>
</template>
