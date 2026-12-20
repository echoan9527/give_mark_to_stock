<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const storageKey = 'main-board-sidebar-collapsed'
const collapsed = ref(localStorage.getItem(storageKey) === '1')
const toggleLabel = computed(() => (collapsed.value ? '展开菜单' : '收起菜单'))

watch(collapsed, (value) => {
  localStorage.setItem(storageKey, value ? '1' : '0')
})
</script>

<template>
  <div class="shell" :class="{ 'sidebar-collapsed': collapsed }">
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
    </aside>

    <main class="content">
      <RouterView />
    </main>
  </div>
</template>
