<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { createPosition, deletePosition, fetchPositions, updatePosition } from '../api'
import type { PositionItem, PositionPayload } from '../types'

const statusFilter = ref<'open' | 'closed' | 'all'>('open')
const items = ref<PositionItem[]>([])
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const feedback = ref('')
const editingId = ref<number | null>(null)

function todayIso() {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

const form = ref<PositionPayload>({
  symbol: '',
  name: '',
  buy_date: todayIso(),
  buy_price: 0,
  shares: 100,
  signal_regime: '弱',
  note: ''
})

const stopLossPreview = computed(() => {
  const price = Number(form.value.buy_price)
  return price > 0 ? (price * 0.91).toFixed(3) : '-'
})

const trailStartPreview = computed(() => {
  const price = Number(form.value.buy_price)
  return price > 0 ? (price * 1.2).toFixed(3) : '-'
})

const openItems = computed(() => items.value.filter((item) => item.status === 'open'))

const portfolioSummary = computed(() => {
  let totalCost = 0
  let totalMarket = 0
  let quotedCount = 0
  for (const item of openItems.value) {
    const cost = item.cost_value ?? item.buy_price * item.shares
    totalCost += cost
    if (item.market_value !== null && item.market_value !== undefined) {
      totalMarket += item.market_value
      quotedCount += 1
    } else {
      totalMarket += cost
    }
  }
  const pnl = quotedCount > 0 ? totalMarket - totalCost : null
  const pnlRate = pnl !== null && totalCost > 0 ? pnl / totalCost : null
  return {
    count: openItems.value.length,
    totalCost,
    totalMarket: quotedCount > 0 ? totalMarket : null,
    pnl,
    pnlRate
  }
})

function formatMoney(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function formatSignedMoney(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  const prefix = value > 0 ? '+' : ''
  return `${prefix}${formatMoney(value)}`
}

function formatPct(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  const prefix = value > 0 ? '+' : ''
  return `${prefix}${(value * 100).toFixed(2)}%`
}

function pnlClass(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return ''
  if (value > 0) return 'cell-up'
  if (value < 0) return 'cell-down'
  return ''
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res = await fetchPositions(statusFilter.value)
    items.value = res.positions
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

function resetForm() {
  editingId.value = null
  form.value = {
    symbol: '',
    name: '',
    buy_date: todayIso(),
    buy_price: 0,
    shares: 100,
    signal_regime: '弱',
    note: ''
  }
}

function startEdit(item: PositionItem) {
  editingId.value = item.id
  feedback.value = ''
  error.value = ''
  form.value = {
    symbol: item.symbol,
    name: item.name,
    buy_date: item.buy_date,
    buy_price: item.buy_price,
    shares: item.shares,
    signal_regime: item.signal_regime || '弱',
    note: item.note || ''
  }
}

async function submitForm() {
  saving.value = true
  error.value = ''
  feedback.value = ''
  try {
    const payload: PositionPayload = {
      symbol: form.value.symbol.trim(),
      name: form.value.name.trim(),
      buy_date: form.value.buy_date,
      buy_price: Number(form.value.buy_price),
      shares: Number(form.value.shares),
      signal_regime: form.value.signal_regime,
      note: form.value.note.trim()
    }
    if (editingId.value !== null) {
      await updatePosition(editingId.value, payload)
      feedback.value = `已更新持仓 ${payload.symbol}`
    } else {
      await createPosition(payload)
      feedback.value = `已新增持仓 ${payload.symbol}`
    }
    resetForm()
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

async function toggleStatus(item: PositionItem) {
  error.value = ''
  feedback.value = ''
  const nextStatus = item.status === 'open' ? 'closed' : 'open'
  try {
    await updatePosition(item.id, { status: nextStatus })
    feedback.value = `${item.symbol} 已设为${nextStatus === 'open' ? '持仓中' : '已平仓'}`
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

async function removeItem(item: PositionItem) {
  if (!window.confirm(`确认删除持仓记录 ${item.symbol} ${item.name}？`)) return
  error.value = ''
  feedback.value = ''
  try {
    await deletePosition(item.id)
    feedback.value = `已删除 ${item.symbol}`
    if (editingId.value === item.id) resetForm()
    await load()
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  }
}

function switchFilter(next: 'open' | 'closed' | 'all') {
  statusFilter.value = next
  load()
}

onMounted(load)
</script>

<template>
  <div class="view">
    <header class="page-head">
      <div>
        <p class="eyebrow">POSITIONS</p>
        <h2>持仓管理</h2>
      </div>
      <button type="button" @click="load">刷新</button>
    </header>

    <section class="summary">
      <div class="summary-head">
        <h2>{{ editingId !== null ? `编辑持仓 #${editingId}` : '新增实盘持仓' }}</h2>
        <span class="hint-text">止损参考(-9%)：{{ stopLossPreview }} ｜ 止盈启动(+20%)：{{ trailStartPreview }}</span>
      </div>
      <form class="pos-form" @submit.prevent="submitForm">
        <label>
          股票代码 *
          <input v-model="form.symbol" required placeholder="例如 601998" maxlength="6" />
        </label>
        <label>
          股票名称（可留空自动匹配）
          <input v-model="form.name" placeholder="例如 中信银行" />
        </label>
        <label>
          买入日 *
          <input v-model="form.buy_date" type="date" required />
        </label>
        <label>
          买入价 *
          <input v-model.number="form.buy_price" type="number" step="0.001" min="0.001" required />
        </label>
        <label>
          买入股数
          <input v-model.number="form.shares" type="number" step="100" min="0" />
        </label>
        <label>
          信号日市场环境
          <select v-model="form.signal_regime">
            <option value="强">强</option>
            <option value="中">中</option>
            <option value="弱">弱</option>
            <option value="">未填写</option>
          </select>
        </label>
        <label class="pos-note-field">
          备注
          <input v-model="form.note" placeholder="如：1/4仓位、突破买入" />
        </label>
        <div class="pos-actions">
          <button type="submit" class="btn-primary" :disabled="saving">
            {{ saving ? '保存中...' : editingId !== null ? '保存修改' : '添加持仓' }}
          </button>
          <button v-if="editingId !== null" type="button" @click="resetForm">取消编辑</button>
        </div>
      </form>
      <p v-if="feedback" class="notice">{{ feedback }}</p>
      <p v-if="error" class="error">{{ error }}</p>
    </section>

    <section v-if="portfolioSummary.count > 0" class="summary">
      <div class="summary-head">
        <h2>持仓实时汇总（持仓中 {{ portfolioSummary.count }} 只）</h2>
        <span class="hint-text">基于 MySQL 最新已入库日线收盘价</span>
      </div>
      <dl class="metrics">
        <div>
          <dt>总买入成本</dt>
          <dd>{{ formatMoney(portfolioSummary.totalCost) }}</dd>
        </div>
        <div>
          <dt>当前总市值</dt>
          <dd>{{ formatMoney(portfolioSummary.totalMarket) }}</dd>
        </div>
        <div>
          <dt>总浮动盈亏</dt>
          <dd :class="pnlClass(portfolioSummary.pnl)">{{ formatSignedMoney(portfolioSummary.pnl) }}</dd>
        </div>
        <div>
          <dt>总盈亏率</dt>
          <dd :class="pnlClass(portfolioSummary.pnlRate)">{{ formatPct(portfolioSummary.pnlRate) }}</dd>
        </div>
      </dl>
    </section>

    <div class="tabs">
      <button :class="{ active: statusFilter === 'open' }" type="button" @click="switchFilter('open')">持仓中</button>
      <button :class="{ active: statusFilter === 'closed' }" type="button" @click="switchFilter('closed')">已平仓</button>
      <button :class="{ active: statusFilter === 'all' }" type="button" @click="switchFilter('all')">全部</button>
    </div>

    <p v-if="loading" class="empty">正在读取持仓记录...</p>
    <div v-else-if="!items.length" class="empty">暂无持仓记录。可在上方表单中添加实盘持仓，下次扫描会自动做卖出检查。</div>
    <div v-else class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>代码</th>
            <th>名称</th>
            <th>状态</th>
            <th>买入日</th>
            <th>买入价</th>
            <th>最新收盘</th>
            <th>买入数量</th>
            <th>持仓市值</th>
            <th>浮动盈亏</th>
            <th>盈亏率</th>
            <th>止损线(-9%)</th>
            <th>止盈启动(+20%)</th>
            <th>信号日环境</th>
            <th>备注</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in items" :key="item.id">
            <td>{{ item.symbol }}</td>
            <td>{{ item.name || '-' }}</td>
            <td>
              <span class="status" :class="item.status === 'open' ? 'succeeded' : 'skipped'">
                {{ item.status === 'open' ? '持仓中' : '已平仓' }}
              </span>
            </td>
            <td>{{ item.buy_date }}</td>
            <td>{{ item.buy_price.toFixed(3) }}</td>
            <td>
              <span v-if="item.latest_close !== null && item.latest_close !== undefined">
                {{ item.latest_close.toFixed(3) }}
                <small v-if="item.latest_trade_date" class="sub-date">{{ item.latest_trade_date.slice(5) }}</small>
              </span>
              <span v-else>-</span>
            </td>
            <td>{{ item.shares }}</td>
            <td>{{ formatMoney(item.market_value) }}</td>
            <td :class="pnlClass(item.unrealized_pnl)">{{ formatSignedMoney(item.unrealized_pnl) }}</td>
            <td :class="pnlClass(item.unrealized_pnl_rate)">{{ formatPct(item.unrealized_pnl_rate) }}</td>
            <td>{{ (item.buy_price * 0.91).toFixed(3) }}</td>
            <td>{{ (item.buy_price * 1.2).toFixed(3) }}</td>
            <td>{{ item.signal_regime || '-' }}</td>
            <td>{{ item.note || '-' }}</td>
            <td class="row-actions">
              <button type="button" class="btn-sm" @click="startEdit(item)">编辑</button>
              <button type="button" class="btn-sm" @click="toggleStatus(item)">
                {{ item.status === 'open' ? '平仓' : '重开' }}
              </button>
              <button type="button" class="btn-sm btn-danger" @click="removeItem(item)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
