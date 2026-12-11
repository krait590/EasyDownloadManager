import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import './assets/main.css'

const params = new URLSearchParams(window.location.search || '')
if (params.get('capture') === '1') {
  import('./CaptureWindow.vue').then(({ default: CaptureWindow }) => {
    createApp(CaptureWindow).mount('#app')
  })
} else {
  const app = createApp(App)
  app.use(createPinia())
  app.use(router)
  app.mount('#app')
}
