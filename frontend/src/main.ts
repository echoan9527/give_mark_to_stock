import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LatestView from './views/LatestView.vue'
import HistoryView from './views/HistoryView.vue'
import PositionsView from './views/PositionsView.vue'
import LoginView from './views/LoginView.vue'
import { setUnauthorizedHandler } from './api'
import { clearAuthUser, ensureAuthChecked } from './auth'
import './styles.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
    { path: '/', name: 'latest', component: LatestView },
    { path: '/history', name: 'history', component: HistoryView },
    { path: '/positions', name: 'positions', component: PositionsView }
  ]
})

router.beforeEach(async (to) => {
  const user = await ensureAuthChecked()
  if (to.meta.public) {
    if (user && to.path === '/login') {
      return { path: '/' }
    }
    return true
  }
  if (!user) {
    return { path: '/login', query: to.fullPath && to.fullPath !== '/' ? { redirect: to.fullPath } : undefined }
  }
  return true
})

setUnauthorizedHandler(() => {
  clearAuthUser()
  if (router.currentRoute.value.path !== '/login') {
    router.replace({
      path: '/login',
      query: router.currentRoute.value.fullPath !== '/' ? { redirect: router.currentRoute.value.fullPath } : undefined
    })
  }
})

createApp(App).use(router).mount('#app')
