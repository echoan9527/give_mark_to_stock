<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchLatest } from '../api'
import type { LatestResponse } from '../types'
import DataTable from '../components/DataTable.vue'
import RunSummary from '../components/RunSummary.vue'

const data = ref<LatestResponse | null>(null)
const loading = ref(true)
const error = ref('')
const tab = ref<'buy' | 'sell'>('buy')

const buyCount = computed(() => data.value?.result?.buy_signals?.length || 0)
const sellChecks = computed(() => data.value?.result?.sell_checks || [])
const sellAlertCount = computed(
  () => sellChecks.value.filter((row) => row['操作建议'] === '明日开盘卖出').length
)

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await fetchLatest()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="view">
    <header class="page-head">
      <div>
        <p class="eyebrow">LATEST</p>
        <h2>最新归档结果</h2>
      </div>
      <button type="button" @click="load">刷新</button>
    </header>

    <p v-if="loading" class="empty">正在读取归档结果...</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <template v-else>
      <p v-if="data?.stale_notice" class="warning">{{ data.stale_notice }}</p>
      <RunSummary :run="data?.result || null" title="最新成功批次" />
      <RunSummary v-if="data?.recent_run?.run_id !== data?.result?.run_id" :run="data?.recent_run || null" title="最近任务状态" />

      <div class="tabs">
        <button :class="{ active: tab === 'buy' }" type="button" @click="tab = 'buy'">
          买入候选 <span class="tab-badge">{{ buyCount }}</span>
        </button>
        <button :class="{ active: tab === 'sell' }" type="button" @click="tab = 'sell'">
          卖出检查 <span class="tab-badge">{{ sellChecks.length }}</span>
          <span v-if="sellAlertCount > 0" class="tab-badge tab-badge-alert">需卖 {{ sellAlertCount }}</span>
        </button>
      </div>

      <DataTable
        v-if="tab === 'buy'"
        :rows="data?.result?.buy_signals || []"
        empty-text="该批次没有买入候选。"
      />
      <DataTable
        v-else
        :rows="data?.result?.sell_checks || []"
        empty-text="该批次没有持仓卖出检查记录。"
      />
    </template>
  </div>
</template>
