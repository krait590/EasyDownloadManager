import { createRouter, createWebHashHistory } from 'vue-router'

// file:// 协议下必须 hash 模式
const routes = [
  { path: '/', redirect: '/downloading' },
  { path: '/downloading', component: () => import('../views/DownloadingView.vue') },
  { path: '/completed', component: () => import('../views/CompletedView.vue') },
  { path: '/recycle', component: () => import('../views/RecycleView.vue') },
  { path: '/sniffer', component: () => import('../views/SnifferView.vue') },
  { path: '/browser', component: () => import('../views/BrowserIntegrationView.vue') },
  { path: '/link', component: () => import('../views/LinkView.vue') },
  { path: '/vault', component: () => import('../views/VaultView.vue') },
  { path: '/chains', component: () => import('../views/ChainsView.vue') },
  { path: '/settings', component: () => import('../views/SettingsView.vue') }
]

export default createRouter({
  history: createWebHashHistory(),
  routes
})
