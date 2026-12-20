<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { fetchMarketBreadth } from '../api'
import type { BreadthPoint } from '../types'

const days = ref<30 | 60 | 90>(60)
const series = ref<BreadthPoint[]>([])
const loading = ref(true)
const error = ref('')
const hoveredIndex = ref<number | null>(null)
const wrapRef = ref<HTMLDivElement | null>(null)
const chartWidth = ref(960)

const HEIGHT = 220
const PAD = { top: 18, right: 24, bottom: 28, left: 46 }
const innerWidth = computed(() => Math.max(200, chartWidth.value - PAD.left - PAD.right))
const INNER_H = HEIGHT - PAD.top - PAD.bottom

let resizeObserver: ResizeObserver | null = null

function xAt(index: number, count: number) {
  if (count <= 1) return PAD.left + innerWidth.value / 2
  return PAD.left + (index / (count - 1)) * innerWidth.value
}

function yAt(ratio: number) {
  const clamped = Math.max(0, Math.min(1, ratio))
  return PAD.top + (1 - clamped) * INNER_H
}

const ma20Path = computed(() => {
  const n = series.value.length
  if (!n) return ''
  return series.value
    .map((pt, i) => `${i === 0 ? 'M' : 'L'} ${xAt(i, n).toFixed(1)} ${yAt(pt.ma20_ratio).toFixed(1)}`)
    .join(' ')
})

const ma60Path = computed(() => {
  const n = series.value.length
  if (!n) return ''
  return series.value
    .map((pt, i) => `${i === 0 ? 'M' : 'L'} ${xAt(i, n).toFixed(1)} ${yAt(pt.ma60_ratio).toFixed(1)}`)
    .join(' ')
})

const xTicks = computed(() => {
  const n = series.value.length
  if (!n) return []
  if (n <= 5) {
    return series.value.map((pt, idx) => ({
      idx,
      x: xAt(idx, n),
      label: pt.date.slice(5)
    }))
  }
  const indices = Array.from({ length: 5 }, (_, i) => Math.round((i * (n - 1)) / 4))
  return Array.from(new Set(indices)).map((idx) => ({
    idx,
    x: xAt(idx, n),
    label: series.value[idx].date.slice(5)
  }))
})

const activePoint = computed(() => {
  if (!series.value.length) return null
  const idx = hoveredIndex.value !== null ? hoveredIndex.value : series.value.length - 1
  return series.value[idx] || null
})

const activeIndex = computed(() => {
  if (!series.value.length) return -1
  return hoveredIndex.value !== null ? hoveredIndex.value : series.value.length - 1
})

function onSvgMove(event: MouseEvent) {
  const n = series.value.length
  if (!n) return
  const svg = event.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  const relX = ((event.clientX - rect.left) / rect.width) * chartWidth.value
  const ratio = (relX - PAD.left) / innerWidth.value
  const idx = Math.round(Math.max(0, Math.min(1, ratio)) * (n - 1))
  hoveredIndex.value = idx
}

function onSvgLeave() {
  hoveredIndex.value = null
}

function pct(value: number) {
  return `${(value * 100).toFixed(1)}%`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await fetchMarketBreadth(days.value)
    series.value = res.series
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function selectDays(next: 30 | 60 | 90) {
  if (days.value === next) return
  days.value = next
  load()
}

defineExpose({ reload: load })

function syncWidth() {
  if (!wrapRef.value) return
  const measured = Math.floor(wrapRef.value.clientWidth)
  if (measured > 0) {
    chartWidth.value = Math.max(520, measured)
  }
}

onMounted(() => {
  syncWidth()
  if (typeof ResizeObserver !== 'undefined' && wrapRef.value) {
    resizeObserver = new ResizeObserver(syncWidth)
    resizeObserver.observe(wrapRef.value)
  }
  load()
})

onUnmounted(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <section class="summary breadth-card">
    <div class="summary-head breadth-head">
      <div class="breadth-title-group">
        <h2>市场宽度走势（MA20 / MA60）</h2>
        <div v-if="activePoint" class="breadth-readout">
          <span class="readout-date">{{ activePoint.date }}</span>
          <span class="regime-pill" :class="`regime-${activePoint.regime}`">{{ activePoint.regime }}市</span>
          <span class="legend-ma20">MA20 {{ pct(activePoint.ma20_ratio) }}</span>
          <span class="legend-ma60">MA60 {{ pct(activePoint.ma60_ratio) }}</span>
          <span v-if="activePoint.bench_close !== null" class="readout-bench">
            沪深300 {{ activePoint.bench_close.toFixed(1) }}
          </span>
          <span v-if="loading" class="hint-text">更新中...</span>
        </div>
      </div>
      <div class="view-switch">
        <button
          v-for="opt in ([30, 60, 90] as const)"
          :key="opt"
          type="button"
          class="btn-sm"
          :class="{ active: days === opt }"
          @click="selectDays(opt)"
        >
          近{{ opt }}日
        </button>
      </div>
    </div>

    <div ref="wrapRef" class="chart-wrap" :class="{ 'is-loading': loading }">
      <p v-if="loading && !series.length" class="empty">正在计算市场宽度走势...</p>
      <p v-else-if="error && !series.length" class="error">{{ error }}</p>
      <p v-else-if="!series.length" class="empty">暂无历史日线数据，完成一次全量扫描后将自动展示走势图。</p>
      <svg
        v-else
        :viewBox="`0 0 ${chartWidth} ${HEIGHT}`"
        :height="HEIGHT"
        class="breadth-svg"
        @mousemove="onSvgMove"
        @mouseleave="onSvgLeave"
      >
        <!-- Y-axis grid -->
        <g v-for="tick in [0, 0.25, 0.5, 0.75, 1]" :key="tick">
          <line
            :x1="PAD.left"
            :x2="chartWidth - PAD.right"
            :y1="yAt(tick)"
            :y2="yAt(tick)"
            class="grid-line"
          />
          <text :x="PAD.left - 8" :y="yAt(tick) + 4" class="axis-label" text-anchor="end">
            {{ Math.round(tick * 100) }}%
          </text>
        </g>

        <!-- Strong 55% & Neutral 35% threshold reference lines -->
        <line
          :x1="PAD.left"
          :x2="chartWidth - PAD.right"
          :y1="yAt(0.55)"
          :y2="yAt(0.55)"
          class="threshold-strong"
        />
        <text :x="chartWidth - PAD.right - 2" :y="yAt(0.55) - 4" class="threshold-label-strong" text-anchor="end">
          强市线 55%
        </text>

        <line
          :x1="PAD.left"
          :x2="chartWidth - PAD.right"
          :y1="yAt(0.35)"
          :y2="yAt(0.35)"
          class="threshold-neutral"
        />
        <text :x="chartWidth - PAD.right - 2" :y="yAt(0.35) - 4" class="threshold-label-neutral" text-anchor="end">
          中性线 35%
        </text>

        <!-- MA60 & MA20 series lines -->
        <path :d="ma60Path" class="line-ma60" fill="none" />
        <path :d="ma20Path" class="line-ma20" fill="none" />

        <!-- Crosshair & active markers -->
        <g v-if="activePoint && activeIndex >= 0">
          <line
            :x1="xAt(activeIndex, series.length)"
            :x2="xAt(activeIndex, series.length)"
            :y1="PAD.top"
            :y2="HEIGHT - PAD.bottom"
            class="crosshair"
          />
          <circle
            :cx="xAt(activeIndex, series.length)"
            :cy="yAt(activePoint.ma60_ratio)"
            r="4"
            class="dot-ma60"
          />
          <circle
            :cx="xAt(activeIndex, series.length)"
            :cy="yAt(activePoint.ma20_ratio)"
            r="4.5"
            class="dot-ma20"
          />
        </g>

        <!-- X-axis ticks -->
        <text
          v-for="t in xTicks"
          :key="t.idx"
          :x="t.x"
          :y="HEIGHT - 8"
          class="axis-label"
          text-anchor="middle"
        >
          {{ t.label }}
        </text>
      </svg>
    </div>

    <div class="breadth-guide">
      <div class="breadth-guide-item">
        <span class="guide-dot guide-dot-ma20"></span>
        <span>
          <strong>MA20 宽度</strong>：收盘价站上 20 日均线（约 1 个月均价）的主板股票占比，反映<strong>短期赚钱效应</strong>（强市 ≥ 55%，中性 ≥ 35%）。
        </span>
      </div>
      <div class="breadth-guide-item">
        <span class="guide-dot guide-dot-ma60"></span>
        <span>
          <strong>MA60 宽度</strong>：收盘价站上 60 日均线（约 1 季度均价）的主板股票占比，反映<strong>中期趋势基础</strong>（强市 ≥ 45%，中性 ≥ 25%）。
        </span>
      </div>
      <p class="breadth-guide-rule">
        环境判定：除上述宽度达标外，还需沪深 300 站上 MA20 且 MA20 上行（强市另需指数站上 MA60），任一条件不满足即判为弱市。
      </p>
    </div>
  </section>
</template>
