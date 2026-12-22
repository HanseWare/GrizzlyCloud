import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHashHistory } from 'vue-router'
import '@fontsource-variable/manrope/wght.css'
import './style.css'
import './workspace.css'
import './catalog.css'
import './admin.css'
import App from './App.vue'
import { i18n } from './i18n'
import Dashboard from './Dashboard.vue'

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/reference', name: 'bcReference', component: () => import('./views/Reference.vue') },
    { path: '/', name: 'home', component: Dashboard },
    { path: '/media', name: 'media', component: () => import('./views/Library.vue') },
    { path: '/tags', name: 'tags', component: () => import('./views/Tags.vue') },
    { path: '/catalog', name: 'catalog', component: () => import('./views/Catalog.vue') },
    { path: '/devices', name: 'devices', component: () => import('./views/Devices.vue') },
    { path: '/activity', name: 'activity', component: () => import('./views/Activity.vue') },
    {
      path: '/integrations',
      name: 'integrations',
      component: () => import('./views/Integrations.vue'),
    },
    { path: '/backup', name: 'backup', component: () => import('./views/Backup.vue') },
    { path: '/statistics', name: 'bcStats', component: () => import('./views/Statistics.vue') },
    { path: '/player', name: 'player', component: () => import('./views/AudioPlayer.vue') },
    { path: '/encoder', name: 'encoder', component: () => import('./views/AudioEncoder.vue') },
    { path: '/playlists', name: 'playlists', component: () => import('./views/Playlists.vue') },
    { path: '/models', name: 'models', component: () => import('./views/CustomModels.vue') },
    { path: '/studio', name: 'studio', component: () => import('./views/Studio.vue') },
    { path: '/content', name: 'bcContent', component: () => import('./views/Content.vue') },
    { path: '/sounds', name: 'bcSounds', component: () => import('./views/Sounds.vue') },
    { path: '/rtnl', name: 'bcLog', component: () => import('./views/Telemetry.vue') },
    { path: '/notifications', name: 'bcAlerts', component: () => import('./views/Alerts.vue') },
    { path: '/settings', name: 'bcSettings', component: () => import('./views/Settings.vue') },
    { path: '/certificates', name: 'bcCerts', component: () => import('./views/Certificates.vue') },
    { path: '/accounts', name: 'bcWeb', component: () => import('./views/Access.vue') },
    { path: '/interface', name: 'bcUI', component: () => import('./views/Interface.vue') },
    { path: '/plugins/:key?', name: 'bcPlugins', component: () => import('./views/Plugins.vue') },
    { path: '/setup', name: 'bcSetup', component: () => import('./views/DeviceSetup.vue') },
    { path: '/guide', name: 'bcGuide', component: () => import('./views/Guide.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
createApp(App).use(createPinia()).use(i18n).use(router).mount('#app')
