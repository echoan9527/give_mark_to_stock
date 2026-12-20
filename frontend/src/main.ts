import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LatestView from './views/LatestView.vue'
import HistoryView from './views/HistoryView.vue'
import PositionsView from './views/PositionsView.vue'
import './styles.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'latest', component: LatestView },
    { path: '/history', name: 'history', component: HistoryView },
    { path: '/positions', name: 'positions', component: PositionsView }
  ]
})

createApp(App).use(router).mount('#app')
