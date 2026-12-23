<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { RadioTower, Webhook, Check, Send, RefreshCw } from 'lucide-vue-next'
import { api, ApiError } from '../api'
import { mqttMessages, type Settings } from './mqtt'
import { useInterface } from '../store'
import Button from '../components/ui/button/Button.vue'
const { t, locale } = useI18n({ useScope: 'global' })
const { t: tr } = useI18n({ useScope: 'local', messages: mqttMessages })
const date = (timestamp: string) => new Date(timestamp).toLocaleString(locale.value)
const mqttError = ref('')
const ui = useInterface()
const state = ref<Settings>()
const previous = ref('')
const password = ref('')
const secret = ref('')
const clearPassword = ref(false)
const clearSecret = ref(false)
const error = ref('')
const busy = ref(false)
const requiresPassword = computed(() => {
  if (!state.value?.mqtt.password_set || password.value || clearPassword.value || !previous.value)
    return false
  const before = JSON.parse(previous.value)[0] as Settings['mqtt']
  return (['host', 'port', 'tls', 'tls_ca_file', 'username'] as const).some(
    (key) => state.value?.mqtt[key] !== before[key],
  )
})
const saved = computed(() => JSON.stringify([state.value?.mqtt, state.value?.webhook]))
const dirty = computed(
  () =>
    previous.value !== saved.value ||
    !!password.value ||
    !!secret.value ||
    clearPassword.value ||
    clearSecret.value,
)
let timer: number
let version = 0
async function refresh(statusOnly = false) {
  const token = ++version
  try {
    const result = await api<Settings>('/integrations')
    if (token !== version) return
    if (statusOnly && state.value) {
      state.value.status = result.status
      state.value.mqtt_status = result.mqtt_status
    } else {
      state.value = result
      previous.value = saved.value
      clearPassword.value = clearSecret.value = false
      password.value = secret.value = ''
    }
    if (error.value === 'loadError') error.value = ''
  } catch {
    error.value = 'loadError'
  }
}
async function retry() {
  if (busy.value || dirty.value) return
  busy.value = true
  mqttError.value = ''
  try {
    await api('/integrations/mqtt/retry', 'POST')
    await refresh(true)
  } catch {
    mqttError.value = 'retryFailed'
  } finally {
    busy.value = false
  }
}
async function submit(test = false) {
  if (!state.value || busy.value || (test && dirty.value)) return
  busy.value = true
  error.value = mqttError.value = ''
  try {
    if (test) await api('/integrations/test', 'POST')
    else {
      const { password_set, ...mqtt } = state.value.mqtt
      const { secret_set, ...webhook } = state.value.webhook
      await api('/integrations', 'PUT', {
        mqtt: { ...mqtt, password: clearPassword.value ? '' : password.value || undefined },
        webhook: { ...webhook, secret: clearSecret.value ? '' : secret.value || undefined },
      })
    }
    await refresh(test)
    if (!error.value) ui.notify(test ? 'testRequested' : 'saved')
  } catch (e) {
    if (e instanceof ApiError && e.detail === 'Invalid broker CA file') mqttError.value = 'badCa'
    else error.value = test ? 'testError' : 'saveError'
  } finally {
    busy.value = false
  }
}
onMounted(() => {
  void refresh()
  timer = window.setInterval(() => {
    if (!busy.value && state.value) void refresh(true)
  }, 4000)
})
onUnmounted(() => window.clearInterval(timer))
</script>
<template>
  <header>
    <h1>{{ t('integrations') }}</h1>
    <button class="icon" :aria-label="t('refresh')" @click="refresh(true)"><RefreshCw /></button>
  </header>
  <p v-if="!state && error" class="alert" role="alert">{{ t(error) }}</p>
  <form v-if="state" @submit.prevent="submit()">
    <fieldset class="fields" :disabled="busy">
      <section class="panel fields">
        <div class="section-head wrap">
          <h2 class="inline-actions"><RadioTower class="accent" />MQTT</h2>
          <span class="pill" :class="state.status.mqtt">{{
            t('status.' + state.status.mqtt)
          }}</span>
        </div>
        <p>{{ t('mqttHint') }}</p>
        <div aria-live="polite" v-if="state.mqtt_status.connected_since || state.mqtt_status.error">
          <p v-if="state.mqtt_status.connected_since">
            {{ tr('connected', { time: date(state.mqtt_status.connected_since) }) }}
          </p>
          <p v-if="state.mqtt_status.subscription_denied" class="alert">{{ tr('denied') }}</p>
          <div class="fields" v-if="state.status.mqtt === 'error' && state.mqtt_status.error">
            <p class="alert">{{ tr('problem.' + state.mqtt_status.error) }}</p>
            <p>
              {{ tr('failures', { count: state.mqtt_status.failures }) }} ·
              {{
                state.mqtt_status.retry_at
                  ? tr('next', { time: date(state.mqtt_status.retry_at) })
                  : tr('paused')
              }}
            </p>
            <Button variant="outline" @click="retry" :disabled="dirty"
              ><RefreshCw />{{ tr('retry') }}</Button
            >
          </div>
        </div>
        <p v-if="mqttError" class="alert" role="alert">{{ tr(mqttError) }}</p>
        <label class="toggle"
          ><input type="checkbox" v-model="state.mqtt.enabled" />{{ t('enableMqtt') }}</label
        >
        <div class="broker">
          <label
            >{{ t('host')
            }}<input
              :required="state.mqtt.enabled"
              type="text"
              v-model.trim="state.mqtt.host"
              maxlength="253"
              placeholder="mqtt.example.org"
          /></label>
          <label
            >Port<input type="number" v-model.number="state.mqtt.port" min="1" max="65535" required
          /></label>
          <label class="toggle"
            ><input
              type="checkbox"
              v-model="state.mqtt.tls"
              @change="state.mqtt.tls_ca_file = ''"
            />TLS</label
          >
        </div>
        <label v-if="state.mqtt.tls"
          >{{ tr('ca') }}
          <input
            v-model.trim="state.mqtt.tls_ca_file"
            maxlength="128"
            pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]*\.(pem|crt)"
            placeholder="broker.pem"
          />
          <small>{{ tr('caHint') }}</small>
        </label>
        <p v-else-if="state.mqtt.enabled" class="alert">{{ tr('plain') }}</p>
        <div class="paired">
          <label
            >{{ tr('identification') }}
            <input
              v-model.trim="state.mqtt.identification"
              maxlength="64"
              pattern="[a-zA-Z0-9_.\-]*"
              :placeholder="tr('auto')"
            />
            <small v-if="!dirty">{{ state.mqtt_status.client_id }}</small>
          </label>
          <label
            >{{ t('topic') }}<input v-model.trim="state.mqtt.topic" required maxlength="150"
          /></label>
        </div>
        <div class="paired">
          <label
            >{{ t('username')
            }}<input
              type="text"
              v-model="state.mqtt.username"
              maxlength="200"
              :required="!!password && !clearPassword"
              autocomplete="off"
          /></label>
          <label
            >{{ t('password')
            }}<input
              type="password"
              :disabled="clearPassword"
              v-model="password"
              maxlength="1024"
              autocomplete="new-password"
              :placeholder="t(state.mqtt.password_set ? 'stored' : 'optional')"
          /></label>
        </div>
        <p v-if="requiresPassword" class="alert" role="alert">{{ t('newCredentials') }}</p>
        <label v-if="state.mqtt.password_set" class="toggle"
          ><input type="checkbox" v-model="clearPassword" />{{ t('clearPassword') }}</label
        >
        <label
          >{{ tr('qos') }}
          <select v-model="state.mqtt.qos">
            <option :value="null">{{ tr('defaultQos') }}</option>
            <option v-for="level in [0, 1, 2]" :key="level" :value="level">
              {{ tr('qos' + level) }}
            </option>
          </select>
        </label>
        <label class="toggle"
          ><input type="checkbox" v-model="state.mqtt.retain_will" />{{ tr('will') }}</label
        >
        <label class="toggle"
          ><input type="checkbox" v-model="state.mqtt.disable_on_error" />{{ tr('disable') }}</label
        >
        <label class="toggle"
          ><input type="checkbox" v-model="state.mqtt.discovery" />Home Assistant Discovery</label
        >
        <label class="toggle"
          ><input type="checkbox" v-model="state.mqtt.controls" />{{ tr('controls') }}</label
        >
        <small v-if="state.mqtt.controls">{{ tr('controlsHint') }}</small>
        <template v-if="state.mqtt.discovery">
          <div class="paired">
            <label
              >{{ tr('discoveryName') }}
              <input v-model.trim="state.mqtt.hass_name" maxlength="80" required />
            </label>
            <label
              >{{ tr('discoveryId') }}
              <input
                v-model.trim="state.mqtt.hass_id"
                maxlength="64"
                pattern="[a-zA-Z0-9_\-]*"
                :placeholder="tr('auto')"
              />
              <small v-if="!dirty">{{ state.mqtt_status.discovery_id }}</small>
            </label>
          </div>
          <p>{{ tr('discoveryHint') }}</p>
        </template>
      </section>
      <section class="panel fields">
        <div class="section-head wrap">
          <h2 class="inline-actions"><Webhook class="accent" />Webhook</h2>
          <span class="pill" :class="state.status.webhook">{{
            t('status.' + state.status.webhook)
          }}</span>
        </div>
        <p>{{ t('webhookHint') }}</p>
        <label class="toggle"
          ><input type="checkbox" v-model="state.webhook.enabled" />{{ t('enableHook') }}</label
        >
        <label
          >URL<input
            v-model.trim="state.webhook.url"
            type="url"
            :required="state.webhook.enabled"
            placeholder="https://example.org/hook"
        /></label>
        <label
          >{{ t('secret')
          }}<input
            type="password"
            autocomplete="new-password"
            :disabled="clearSecret"
            v-model="secret"
            maxlength="1024"
            :placeholder="t(state.webhook.secret_set ? 'stored' : 'optional')"
        /></label>
        <label v-if="state.webhook.secret_set" class="toggle"
          ><input type="checkbox" v-model="clearSecret" />{{ t('clearSecret') }}</label
        >
      </section>
      <p>{{ t('integrationHint') }}</p>
      <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
      <div class="inline-actions">
        <Button type="submit" :disabled="!dirty || requiresPassword"
          ><Check />{{ t('save') }}</Button
        >
        <Button
          variant="outline"
          :disabled="dirty || (!state.mqtt.enabled && !state.webhook.enabled)"
          @click="submit(true)"
          ><Send />{{ t('test') }}</Button
        >
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
small {
  overflow-wrap: anywhere;
}
</style>
