<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = defineProps<{
  rows: Record<string, unknown>[]
  emptyText: string
  tableKey?: string
  compactColumns?: string[]
}>()

type ViewMode = 'compact' | 'full' | 'custom'

const query = ref('')
const sortColumn = ref('')
const sortDirection = ref<'asc' | 'desc'>('asc')
const showPicker = ref(false)

const storageKey = computed(() => (props.tableKey ? `main-board-table-cols:${props.tableKey}` : ''))

function loadSavedPref(): { mode: ViewMode; custom: string[] } | null {
  if (!storageKey.value) return null
  try {
    const raw = localStorage.getItem(storageKey.value)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (parsed && (parsed.mode === 'compact' || parsed.mode === 'full' || parsed.mode === 'custom')) {
      return {
        mode: parsed.mode,
        custom: Array.isArray(parsed.custom) ? parsed.custom : []
      }
    }
  } catch {
    // ignore corrupt storage
  }
  return null
}

const initialPref = loadSavedPref()
const viewMode = ref<ViewMode>(
  initialPref?.mode ?? (props.compactColumns && props.compactColumns.length ? 'compact' : 'full')
)
const customColumns = ref<string[]>(initialPref?.custom ?? [])

const allColumns = computed(() => {
  const first = props.rows[0]
  return first ? Object.keys(first) : []
})

const hasCompact = computed(() => Boolean(props.compactColumns && props.compactColumns.length > 0))

const visibleColumns = computed(() => {
  if (!allColumns.value.length) return []
  if (viewMode.value === 'full') return allColumns.value
  if (viewMode.value === 'compact' && hasCompact.value) {
    const preferred = props.compactColumns!.filter((col) => allColumns.value.includes(col))
    return preferred.length ? preferred : allColumns.value
  }
  if (viewMode.value === 'custom' && customColumns.value.length) {
    const selected = allColumns.value.filter((col) => customColumns.value.includes(col))
    return selected.length ? selected : allColumns.value
  }
  return allColumns.value
})

function persistPref() {
  if (!storageKey.value) return
  try {
    localStorage.setItem(
      storageKey.value,
      JSON.stringify({ mode: viewMode.value, custom: customColumns.value })
    )
  } catch {
    // ignore quota errors
  }
}

watch([viewMode, customColumns], persistPref, { deep: true })

function setMode(mode: 'compact' | 'full') {
  viewMode.value = mode
  showPicker.value = false
}

function toggleColumn(col: string) {
  const base =
    viewMode.value === 'custom' && customColumns.value.length
      ? [...customColumns.value]
      : [...visibleColumns.value]
  const idx = base.indexOf(col)
  if (idx >= 0) {
    if (base.length <= 1) return // keep at least 1 column
    base.splice(idx, 1)
  } else {
    base.push(col)
  }
  customColumns.value = base
  viewMode.value = 'custom'
}

function isColumnVisible(col: string) {
  return visibleColumns.value.includes(col)
}

const filteredRows = computed(() => {
  const text = query.value.trim().toLowerCase()
  if (!text) return props.rows
  return props.rows.filter((row) => JSON.stringify(row).toLowerCase().includes(text))
})

const pctColumns = new Set(['当前盈亏率', '从高点回撤', '建议单票仓位', '距MA20', '距MA60'])

const sortedRows = computed(() => {
  if (!sortColumn.value) return filteredRows.value
  const column = sortColumn.value
  const direction = sortDirection.value === 'asc' ? 1 : -1
  return [...filteredRows.value].sort((left, right) => compareValues(column, left[column], right[column]) * direction)
})

function displayStockCode(value: unknown) {
  const text = String(value).trim()
  return /^\d+$/.test(text) ? text.padStart(6, '0') : text
}

function sortableText(column: string, value: unknown) {
  if (value === null || value === undefined) return ''
  if (column === '代码') return displayStockCode(value)
  return String(value).trim()
}

function compareValues(column: string, left: unknown, right: unknown) {
  if (typeof left === 'number' && typeof right === 'number') {
    return left - right
  }

  const leftNumber = Number(left)
  const rightNumber = Number(right)
  const canCompareAsNumber =
    left !== null &&
    left !== undefined &&
    right !== null &&
    right !== undefined &&
    sortableText(column, left) !== '' &&
    sortableText(column, right) !== '' &&
    Number.isFinite(leftNumber) &&
    Number.isFinite(rightNumber)

  if (canCompareAsNumber && column !== '代码') {
    return leftNumber - rightNumber
  }

  return sortableText(column, left).localeCompare(sortableText(column, right), 'zh-CN', {
    numeric: true,
    sensitivity: 'base'
  })
}

function toggleSort(column: string) {
  if (sortColumn.value !== column) {
    sortColumn.value = column
    sortDirection.value = 'asc'
    return
  }

  if (sortDirection.value === 'asc') {
    sortDirection.value = 'desc'
    return
  }

  sortColumn.value = ''
  sortDirection.value = 'asc'
}

function sortMark(column: string) {
  if (sortColumn.value !== column) return ''
  return sortDirection.value === 'asc' ? '↑' : '↓'
}

function display(column: string, value: unknown) {
  if (value === null || value === undefined) return ''
  if (column === '代码') return displayStockCode(value)
  if (typeof value === 'number') {
    if (pctColumns.has(column)) return `${(value * 100).toFixed(2)}%`
    return Number.isInteger(value) ? value.toString() : value.toFixed(3).replace(/0+$/, '').replace(/\.$/, '')
  }
  return String(value)
}

function rowClass(row: Record<string, unknown>) {
  const action = row['操作建议']
  if (action === '明日开盘卖出') return 'row-sell'
  if (action === '检查行情数据' || action === '检查持仓数据') return 'row-warn'
  return ''
}

function cellClass(column: string, value: unknown) {
  if (column === '操作建议') {
    if (value === '明日开盘卖出') return 'cell-sell'
    if (value === '检查行情数据' || value === '检查持仓数据') return 'cell-warn'
  }
  if (column === '当前盈亏率' && typeof value === 'number' && !Number.isNaN(value)) {
    if (value > 0) return 'cell-up'
    if (value < 0) return 'cell-down'
  }
  return ''
}
</script>

<template>
  <div class="table-block">
    <div class="table-tools" v-if="rows.length">
      <div class="table-tools-left">
        <input v-model="query" type="search" placeholder="搜索代码或名称" />
        <span class="table-count">{{ sortedRows.length }} / {{ rows.length }}</span>
      </div>
      <div class="table-tools-right">
        <div v-if="hasCompact" class="view-switch">
          <button
            type="button"
            class="btn-sm"
            :class="{ active: viewMode === 'compact' }"
            @click="setMode('compact')"
          >
            精简视图
          </button>
          <button
            type="button"
            class="btn-sm"
            :class="{ active: viewMode === 'full' }"
            @click="setMode('full')"
          >
            完整视图
          </button>
        </div>
        <button
          type="button"
          class="btn-sm"
          :class="{ active: showPicker || viewMode === 'custom' }"
          @click="showPicker = !showPicker"
        >
          列设置 ({{ visibleColumns.length }}/{{ allColumns.length }})
        </button>
      </div>
    </div>

    <div v-if="showPicker && allColumns.length" class="col-picker">
      <div class="col-picker-head">
        <span>勾选要显示的列（自动记住选择）</span>
        <div class="col-picker-actions">
          <button v-if="hasCompact" type="button" class="btn-sm" @click="setMode('compact')">恢复精简</button>
          <button type="button" class="btn-sm" @click="setMode('full')">全选</button>
          <button type="button" class="btn-sm" @click="showPicker = false">收起</button>
        </div>
      </div>
      <div class="col-picker-grid">
        <label v-for="col in allColumns" :key="col" class="col-option">
          <input type="checkbox" :checked="isColumnVisible(col)" @change="toggleColumn(col)" />
          <span>{{ col }}</span>
        </label>
      </div>
    </div>

    <div v-if="!rows.length" class="empty">{{ emptyText }}</div>
    <div v-else class="table-wrap">
      <table>
        <thead>
          <tr>
            <th
              v-for="column in visibleColumns"
              :key="column"
              :aria-sort="sortColumn === column ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'"
            >
              <button class="sort-button" type="button" @click="toggleSort(column)">
                <span>{{ column }}</span>
                <span class="sort-mark">{{ sortMark(column) }}</span>
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in sortedRows" :key="index" :class="rowClass(row)">
            <td v-for="column in visibleColumns" :key="column" :class="cellClass(column, row[column])">
              {{ display(column, row[column]) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
