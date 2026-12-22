import { createApp } from 'vue';
import { createPinia } from 'pinia';
import { createRouter, createWebHashHistory } from 'vue-router';
import App from './App.vue';
import Dashboard from './views/Dashboard.vue';
import Monitor from './views/Monitor.vue';
import Playback from './views/Playback.vue';
import Archives from './views/Archives.vue';
import Personnel from './views/Personnel.vue';
import Settings from './views/Settings.vue';
import './styles/base.scss';
import './styles/compact.scss';

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', component: Dashboard },
    { path: '/monitor', component: Monitor },
    { path: '/playback', component: Playback },
    { path: '/archives', component: Archives },
    { path: '/personnel', component: Personnel },
    { path: '/settings', component: Settings },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
});
createApp(App).use(createPinia()).use(router).mount('#app');
