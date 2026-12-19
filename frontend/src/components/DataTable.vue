<script setup lang="ts">
import { computed, ref } from 'vue'

const props = defineProps<{
  rows: Record<string, unknown>[]
  emptyText: string
}>()

const query = ref('')
const sortColumn = ref('')
const sortDirection = ref<'asc' | 'desc'>('asc')

const columns = computed(() => {
  const first = props.rows[0]
  return first ? Object.keys(first) : []
})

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
      <input v-model="query" type="search" placeholder="搜索代码或名称" />
      <span>{{ sortedRows.length }} / {{ rows.length }}</span>
    </div>
    <div v-if="!rows.length" class="empty">{{ emptyText }}</div>
    <div v-else class="table-wrap">
      <table>
        <thead>
          <tr>
            <th v-for="column in columns" :key="column" :aria-sort="sortColumn === column ? (sortDirection === 'asc' ? 'ascending' : 'descending') : 'none'">
              <button class="sort-button" type="button" @click="toggleSort(column)">
                <span>{{ column }}</span>
                <span class="sort-mark">{{ sortMark(column) }}</span>
              </button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in sortedRows" :key="index" :class="rowClass(row)">
            <td v-for="column in columns" :key="column" :class="cellClass(column, row[column])">
              {{ display(column, row[column]) }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
