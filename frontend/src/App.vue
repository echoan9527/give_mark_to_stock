<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { changePassword, logout } from './api'
import { clearAuthUser, currentUser } from './auth'

const route = useRoute()
const router = useRouter()

const storageKey = 'main-board-sidebar-collapsed'
const collapsed = ref(localStorage.getItem(storageKey) === '1')
const toggleLabel = computed(() => (collapsed.value ? '展开菜单' : '收起菜单'))
const isPublicPage = computed(() => Boolean(route.meta.public))

watch(collapsed, (value) => {
  localStorage.setItem(storageKey, value ? '1' : '0')
})

const showPasswordModal = ref(false)
const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')
const pwSaving = ref(false)
const pwError = ref('')
const toastMessage = ref('')
let toastTimer: number | null = null

function showToast(message: string) {
  toastMessage.value = message
  if (toastTimer !== null) window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => {
    toastMessage.value = ''
    toastTimer = null
  }, 3000)
}

function openPasswordModal() {
  oldPassword.value = ''
  newPassword.value = ''
  confirmPassword.value = ''
  pwError.value = ''
  showPasswordModal.value = true
}

async function handleChangePassword() {
  pwError.value = ''
  if (newPassword.value.length < 6) {
    pwError.value = '新密码长度至少为 6 位'
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    pwError.value = '两次输入的新密码不一致'
    return
  }
  pwSaving.value = true
  try {
    await changePassword(oldPassword.value, newPassword.value)
    oldPassword.value = ''
    newPassword.value = ''
    confirmPassword.value = ''
    showPasswordModal.value = false
    showToast('密码修改成功，下次登录请使用新密码')
  } catch (err) {
    pwError.value = err instanceof Error ? err.message : String(err)
  } finally {
    pwSaving.value = false
  }
}

async function handleLogout() {
  try {
    await logout()
  } finally {
    clearAuthUser()
    await router.replace('/login')
  }
}
</script>

<template>
  <RouterView v-if="isPublicPage" />
  <div v-else class="shell" :class="{ 'sidebar-collapsed': collapsed }">
    <aside class="sidebar">
      <div class="sidebar-top">
        <div class="brand">
          <div class="brand-mark">主</div>
          <div class="brand-text">
            <p class="eyebrow">MAIN BOARD</p>
            <h1>主板实盘信号</h1>
          </div>
        </div>
        <button
          class="sidebar-toggle"
          type="button"
          :aria-label="toggleLabel"
          :aria-expanded="!collapsed"
          :title="toggleLabel"
          @click="collapsed = !collapsed"
        >
          {{ collapsed ? '›' : '‹' }}
        </button>
      </div>
      <nav class="nav">
        <RouterLink to="/">
          <span class="nav-short">新</span>
          <span class="nav-label">最新结果</span>
        </RouterLink>
        <RouterLink to="/history">
          <span class="nav-short">史</span>
          <span class="nav-label">历史归档</span>
        </RouterLink>
        <RouterLink to="/positions">
          <span class="nav-short">仓</span>
          <span class="nav-label">持仓管理</span>
        </RouterLink>
      </nav>

      <div v-if="currentUser" class="sidebar-footer">
        <div class="user-badge" :title="currentUser.username">
          <span class="user-avatar">{{ currentUser.display_name.slice(0, 1).toUpperCase() }}</span>
          <span class="user-name">{{ currentUser.display_name }}</span>
        </div>
        <div class="user-actions">
          <button type="button" class="btn-sm" @click="openPasswordModal">改密码</button>
          <button type="button" class="btn-sm" @click="handleLogout">退出</button>
        </div>
      </div>
    </aside>

    <main class="content">
      <RouterView />
    </main>

    <div v-if="showPasswordModal" class="modal-backdrop" @click.self="showPasswordModal = false">
      <div class="modal-card">
        <div class="summary-head">
          <h2>修改登录密码</h2>
          <button type="button" class="btn-sm" @click="showPasswordModal = false">关闭</button>
        </div>
        <form class="login-form" @submit.prevent="handleChangePassword">
          <label>
            原密码
            <input v-model="oldPassword" type="password" autocomplete="current-password" required />
          </label>
          <label>
            新密码（至少 6 位）
            <input v-model="newPassword" type="password" autocomplete="new-password" minlength="6" required />
          </label>
          <label>
            确认新密码
            <input v-model="confirmPassword" type="password" autocomplete="new-password" minlength="6" required />
          </label>
          <p v-if="pwError" class="error">{{ pwError }}</p>
          <button type="submit" class="btn-primary login-submit" :disabled="pwSaving">
            {{ pwSaving ? '保存中...' : '确认修改' }}
          </button>
        </form>
      </div>
    </div>

    <div v-if="toastMessage" class="toast-banner" role="status">{{ toastMessage }}</div>
  </div>
</template>
