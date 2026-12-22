<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Plus, SlidersHorizontal, Activity, RefreshCw } from 'lucide-vue-next'
import { api, type Diagnostics } from '../api'
import { useLibrary, useInterface } from '../store'
import { date } from '../format'
import Button from '../components/ui/button/Button.vue'
import SectionHead from '../components/SectionHead.vue'
import CachePanel from '../components/CachePanel.vue'
import Speaker from '../components/Speaker.vue'
import type { BoxModel } from '../boxModel'
import BoxModelCatalog from '../components/BoxModelCatalog.vue'
import BoxModelPicture from '../components/BoxModelPicture.vue'
const assignments = ref(new Map<string, BoxModel>())
const library = useLibrary()
const ui = useInterface()
const { t, locale } = useI18n()
const diagnostic = ref<Diagnostics>()
const error = ref(false)
let timer: number
async function refresh() {
  try {
    diagnostic.value = await api<Diagnostics>('/device/diagnostics')
    error.value = false
  } catch {
    error.value = true
  }
}
onMounted(() => {
  void refresh()
  timer = window.setInterval(refresh, 15000)
})
onUnmounted(() => window.clearInterval(timer))
</script>
<template>
  <header>
    <h1>{{ t('devices') }}</h1>
    <Button @click="ui.show({ type: 'guide' })"><Plus />{{ t('guide') }}</Button>
  </header>
  <Speaker />
  <div class="sections">
    <section v-if="library.boxes.length" class="panel">
      <SectionHead :title="t('deviceProfiles')" />
      <div class="row py-4" v-for="item in library.boxes" :key="item.id">
        <button
          class="row device-row"
          :aria-pressed="library.box?.id === item.id"
          @click="library.selected = item.id"
        >
          <BoxModelPicture :model="assignments.get(item.id)" />
          <div class="min-w-0">
            <strong class="block truncate">{{ item.name || item.id }}</strong>
            <small class="block truncate" v-if="assignments.has(item.id)">{{
              assignments.get(item.id)?.name
            }}</small>
            <p>
              {{ item.name ? item.id + ' · ' : ''
              }}{{ item.last_seen ? date(item.last_seen) : t('neverSeen') }}
            </p>
            <small
              >{{ t('speaker') }} {{ (item.speaker + 1) * 25 }}&nbsp;% · {{ t('headphones') }}
              {{ (item.headphones + 1) * 25 }}&nbsp;%</small
            >
            <small class="block" v-if="item.sync"
              >{{
                t(
                  'profile.' +
                    (item.sync.pending ? 'pending' : item.sync.sent_at ? 'sent' : 'unsent'),
                )
              }}<template v-if="item.sync.sent_at">
                <span class="block">{{ t('profile.last') }} · {{ date(item.sync.sent_at) }}</span>
              </template></small
            >
          </div>
          <span class="ml-auto flex items-center gap-2 whitespace-nowrap shrink-0"
            ><span class="dot" :class="{ active: item.online && item.enabled }" />{{
              t(!item.enabled ? 'blocked' : item.online ? 'online' : 'away')
            }}</span
          >
        </button>
        <button
          class="icon"
          :title="t('boxEdit')"
          :aria-label="t('boxEdit') + ' · ' + item.id"
          @click="ui.show({ type: 'profile', profile: item })"
        >
          <SlidersHorizontal />
        </button>
      </div>
      <p>{{ t('onlineHint') }}</p>
    </section>
    <BoxModelCatalog @assignments="assignments = $event" />
    <section class="panel">
      <SectionHead :title="t('diagnostics')"
        ><button class="icon" :aria-label="t('refresh')" @click="refresh"><RefreshCw /></button
      ></SectionHead>
      <p v-if="error" role="alert" class="alert">{{ t('loadError') }}</p>
      <template v-if="diagnostic">
        <p class="inline-actions">
          <Activity class="accent" />{{ t(diagnostic.listening ? 'listening' : 'notListening')
          }}{{ diagnostic.port ? ' · TCP ' + diagnostic.port : '' }}
        </p>
        <dl class="facts">
          <div
            v-for="key in [
              'connections',
              'authenticated',
              'blocked',
              'http_requests',
              'rtnl_frames',
              'malformed_frames',
              'tls_rejections',
            ] as const"
          >
            <dt>{{ t('diag.' + key) }}</dt>
            <dd>{{ diagnostic[key] }}</dd>
          </div>
          <div>
            <dt>{{ t('clientAuth') }}</dt>
            <dd>{{ t(diagnostic.client_auth_required ? 'on' : 'off') }}</dd>
          </div>
          <div>
            <dt>{{ t('cloud') }}</dt>
            <dd>{{ t(diagnostic.cloud_enabled ? 'on' : 'off') }}</dd>
          </div>
          <div>
            <dt>{{ t('expires') }}</dt>
            <dd>
              {{
                diagnostic.certificate_expires_at ? date(diagnostic.certificate_expires_at) : '–'
              }}
            </dd>
          </div>
          <div>
            <dt>{{ t('lastAuth') }}</dt>
            <dd>
              {{ diagnostic.last_authenticated_at ? date(diagnostic.last_authenticated_at) : '–' }}
            </dd>
          </div>
          <div>
            <dt>TLS</dt>
            <dd>{{ diagnostic.last_tls_version || '–' }}</dd>
          </div>
          <div>
            <dt>{{ t('cipher') }}</dt>
            <dd>{{ diagnostic.last_cipher || '–' }}</dd>
          </div>
          <div>
            <dt>
              {{
                locale === 'de'
                  ? 'Letzte bestätigte Client-Signatur'
                  : 'Last verified client signature'
              }}
            </dt>
            <dd>{{ diagnostic.last_client_signature || '–' }}</dd>
          </div>
        </dl>
        <div
          v-if="diagnostic.last_tls_error && diagnostic.last_tls_error_at"
          class="panel my-4"
          role="status"
        >
          <strong
            >{{ locale === 'de' ? 'Letzter TLS-Fehler' : 'Last TLS error' }} ·
            {{ date(diagnostic.last_tls_error_at) }}</strong
          >
          <p class="break-all">{{ diagnostic.last_tls_error }}</p>
          <p>
            CertificateVerify ·
            {{
              diagnostic.rejected_signature ||
              (locale === 'de' ? 'Nicht beobachtet' : 'Not observed')
            }}
          </p>
          <p v-if="diagnostic.last_tls_error === 'WRONG_SIGNATURE_TYPE'">
            {{
              locale === 'de'
                ? 'Die Signatur beim Verbindungsaufbau wurde abgelehnt. Die Box konnte sich bei diesem Versuch nicht anmelden.'
                : 'The handshake signature was rejected. The speaker could not authenticate on this attempt.'
            }}
          </p>
        </div>
        <p>{{ t('diagHint') }}</p>
      </template>
    </section>
    <CachePanel />
  </div>
</template>
