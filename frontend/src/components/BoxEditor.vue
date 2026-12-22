<script setup lang="ts">
import { computed, reactive, ref, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { Check, CloudOff, RotateCcw, RefreshCw, ShieldAlert } from 'lucide-vue-next'
import { useLibrary, useInterface } from '../store'
import { api, type Diagnostics, cloudKeys, type Profile, type CloudKey } from '../api'
import { audioOnly, changedPolicy, editable, needsConfirmation, validField } from '../box-policy'
import { date } from '../format'
import Button from './ui/button/Button.vue'
import Modal from './Modal.vue'
const props = defineProps<{ profile: Profile }>()
const { t } = useI18n()
const library = useLibrary()
const ui = useInterface()
const form = reactive({ ...props.profile })
const chosen = reactive({ ...props.profile.cloud.policy })
function toggleForwarding(event: Event) {
  chosen.enabled = (event.target as HTMLInputElement).checked
  if (!chosen.enabled) {
    chosen.ota_delivery = false
    chosen.cloud_reset = false
  }
}
const tab = ref('device')
const busy = ref(false)
const error = ref('')
const confirmReset = ref(false)
const consent = ref<CloudKey[]>([])
const confirmed = ref<CloudKey[]>([])
const endpoint = '/boxes/' + encodeURIComponent(props.profile.id)
const latest = computed(
  () => library.boxes.find((entry) => entry.id === props.profile.id) ?? props.profile,
)
const delivery = computed(() => latest.value.sync)
const limits = props.profile.cloud.limits
const pattern = computed(() => limits.all_tags && chosen.all_tags)
const tagFeatures = computed(
  () =>
    (limits.content_v2 && chosen.content_v2) ||
    (limits.freshness && chosen.freshness) ||
    (limits.claim && chosen.claim),
)
const preview = ref(false)
onMounted(async () => {
  if (!props.profile.cloud.configured) return
  try {
    preview.value = !(await api<Diagnostics>('/device/diagnostics')).listening
  } catch {
    error.value = 'loadError'
  }
})
const selectable = computed(() => cloudKeys.filter((key) => key !== 'enabled' && limits[key]))
const invalid = computed(
  () => form.override_fields && (!validField(form.field2) || !validField(form.field6)),
)
const changes = computed(() => {
  const fields = Object.fromEntries(
    editable
      .filter(
        (key) =>
          (form.override_fields || !(key === 'field2' || key === 'field6')) &&
          props.profile[key] !== form[key],
      )
      .map((key) => [key, form[key]]),
  )
  const cloud = changedPolicy(props.profile, chosen)
  return Object.keys(cloud).length ? { ...fields, cloud } : fields
})
const dirty = computed(() => Object.keys(changes.value).length > 0)
function requestSave() {
  if (confirmReset.value || consent.value.length || busy.value) return
  if (invalid.value) {
    tab.value = 'device'
    return
  }
  confirmed.value = []
  consent.value = needsConfirmation(props.profile, chosen)
  if (!consent.value.length) void send('patch')
}
async function send(mode: 'reset' | 'patch' | 'sync') {
  if (busy.value) return
  if (
    mode === 'patch' &&
    !needsConfirmation(props.profile, chosen).every((key) => confirmed.value.includes(key))
  )
    return
  busy.value = true
  error.value = ''
  try {
    if (mode === 'reset') await api(endpoint + '/overrides', 'DELETE')
    else if (mode === 'sync') await api(endpoint + '/sync', 'POST')
    else if (dirty.value) await api(endpoint, 'PATCH', changes.value)
    await library.refresh()
    if (mode !== 'sync') {
      ui.close()
      ui.notify('saved')
    }
  } catch {
    error.value = 'saveError'
  } finally {
    busy.value = false
    consent.value = []
  }
}
</script>
<template>
  <Modal :title="t('boxEdit')" :busy="busy" wide>
    <form @submit.prevent="requestSave">
      <fieldset class="fields" :disabled="busy">
        <template v-if="confirmReset">
          <p role="alert">{{ t('boxResetHint') }} {{ t('profile.reset') }}</p>
          <div class="inline-actions">
            <Button variant="outline" @click="confirmReset = false">{{ t('cancel') }}</Button>
            <Button @click="send('reset')">{{ t('boxResetNow') }}</Button>
          </div>
        </template>
        <template v-else-if="consent.length">
          <div class="confirm fields">
            <h3 class="inline-actions danger"><ShieldAlert />{{ t('profile.warning') }}</h3>
            <div v-for="key in consent" :key="key" class="fields">
              <p>{{ t('profile.warn_' + key) }}</p>
              <label class="toggle"
                ><input type="checkbox" v-model="confirmed" :value="key" />{{
                  t('profile.allow_' + key)
                }}</label
              >
            </div>
            <div class="inline-actions">
              <Button variant="outline" @click="consent = []">{{ t('cancel') }}</Button>
              <Button
                class="destructive"
                :disabled="confirmed.length !== consent.length"
                @click="send('patch')"
                >{{ t('profile.confirm') }}</Button
              >
            </div>
          </div>
        </template>
        <template v-else>
          <div class="segment">
            <button
              v-for="key in ['device', 'cloud', 'sync']"
              :key="key"
              type="button"
              @click="tab = key"
              :aria-pressed="tab === key"
            >
              {{ t('profile.' + key) }}
            </button>
          </div>
          <template v-if="tab === 'device'">
            <label
              >{{ t('label')
              }}<input v-model.trim="form.name" maxlength="80" :placeholder="profile.id"
            /></label>
            <label class="toggle"
              ><input v-model="form.enabled" type="checkbox" />{{ t('allowDevice') }}</label
            >
            <p v-if="!form.enabled" class="danger">{{ t('blockedHint') }}</p>
            <h3>{{ t('limits') }}</h3>
            <div class="paired">
              <label v-for="key in ['speaker', 'headphones'] as const" :key="key"
                >{{ t(key) }}
                <select v-model.number="form[key]">
                  <option v-for="i in 4" :value="i - 1">{{ i * 25 }} %</option>
                </select>
              </label>
            </div>
            <label
              >{{ t('led')
              }}<select v-model.number="form.led">
                <option v-for="(key, i) in ['on', 'off', 'dimmed']" :value="i">{{ t(key) }}</option>
              </select></label
            >
            <label class="toggle"
              ><input type="checkbox" v-model="form.skip" />{{ t('skip') }}</label
            >
            <label class="toggle"
              ><input type="checkbox" v-model="form.reverse" />{{ t('reverse') }}</label
            >
            <details class="advanced-settings">
              <summary>Toniebox 2 · MQTT</summary>
              <div class="fields pt-3">
                <p>{{ t('profile.tb2Hint') }}</p>
                <label class="toggle"
                  ><input type="checkbox" v-model="form.baby_mode" />{{ t('profile.baby') }}</label
                >
                <label
                  >{{ t('profile.ring') }} · {{ form.lightring_brightness }} %
                  <input
                    type="range"
                    min="0"
                    max="100"
                    step="1"
                    v-model.number="form.lightring_brightness"
                  />
                </label>
              </div>
            </details>
            <details class="advanced-settings" :open="invalid || undefined">
              <summary>{{ t('profile.advanced') }}</summary>
              <div class="fields pt-3">
                <label class="toggle"
                  ><input type="checkbox" v-model="form.override_cloud" />{{
                    t('profile.local')
                  }}</label
                >
                <p>{{ t('profile.localHint') }}</p>
                <label class="toggle"
                  ><input type="checkbox" v-model="form.override_fields" />{{
                    t('profile.fields')
                  }}</label
                >
                <p>{{ t('profile.fieldsHint') }}</p>
                <div class="paired">
                  <label v-for="key in ['field2', 'field6'] as const"
                    >{{ t('profile.' + key)
                    }}<input
                      type="number"
                      step="1"
                      min="0"
                      max="4294967295"
                      required
                      :disabled="!form.override_fields"
                      v-model.number="form[key]"
                  /></label>
                </div>
                <p v-if="invalid" class="danger">{{ t('profile.invalid') }}</p>
              </div>
            </details>
            <p>{{ t('syncHint') }}</p>
          </template>
          <template v-else-if="tab === 'cloud'">
            <div class="fields" v-if="!profile.cloud.configured || !limits.enabled">
              <h3 class="inline-actions"><CloudOff />{{ t('profile.offline') }}</h3>
              <p>{{ t(profile.cloud.configured ? 'profile.disabled' : 'profile.configure') }}</p>
              <code class="config-hint">GRIZZLYCLOUD_UPSTREAM_CONFIG</code>
              <p>{{ t('profile.configHint') }}</p>
              <a
                class="config-hint underline"
                href="https://hanseware.github.io/GrizzlyCloud/cloud/"
                target="_blank"
                rel="noopener noreferrer"
                >{{ t('profile.guide') }} ↗</a
              >
            </div>
            <template v-else>
              <p v-if="preview" class="inline-actions"><CloudOff />{{ t('profile.preview') }}</p>
              <p>{{ t('profile.limits') }}</p>
              <label class="toggle"
                ><input type="checkbox" :checked="chosen.enabled" @change="toggleForwarding" />{{
                  t('profile.enabled')
                }}</label
              >
              <p v-if="!chosen.enabled">{{ t('profile.paused') }}</p>
              <p v-else-if="!form.enabled" class="danger">{{ t('blockedHint') }}</p>
              <div v-else-if="tagFeatures" class="advanced-settings grid gap-1" aria-live="polite">
                <strong v-if="!pattern && latest.cloud.explicit_count === 0" class="danger">
                  {{ t('profile.noTags') }}
                </strong>
                <strong v-else-if="limits.content_v2 && chosen.content_v2">
                  {{ t(latest.cloud.stream_content ? 'profile.direct' : 'profile.cache') }}
                </strong>
                <p>
                  {{
                    t('profile.tagScope', {
                      manual: latest.cloud.explicit_count,
                      private: latest.cloud.private_count,
                    })
                  }}
                </p>
                <p v-if="pattern">{{ t('profile.allHint') }}</p>
                <p>{{ t('profile.priority') }}</p>
              </div>
              <div class="inline-actions" v-if="limits.content_v2 && limits.freshness">
                <Button
                  variant="outline"
                  type="button"
                  aria-describedby="audio-selection-hint"
                  @click="Object.assign(chosen, audioOnly(chosen, limits))"
                  >{{ t('profile.audioOnly') }}</Button
                >
                <small class="flex-1 min-w-40" id="audio-selection-hint">{{
                  t('profile.presetHint')
                }}</small>
              </div>
              <div class="cloud-grid">
                <label
                  class="toggle"
                  v-for="key in selectable"
                  :key="key"
                  :class="{ danger: key === 'ota_delivery' || key === 'cloud_reset' }"
                  ><input
                    type="checkbox"
                    v-model="chosen[key]"
                    :disabled="!chosen.enabled && (key === 'ota_delivery' || key === 'cloud_reset')"
                  />{{ t('profile.' + key) }}</label
                >
              </div>
            </template>
          </template>
          <template v-else-if="delivery">
            <h3 class="inline-actions">
              <span class="dot" :class="{ active: delivery.sent_at && !delivery.pending }" />{{
                t(
                  'profile.' +
                    (delivery.pending ? 'pending' : delivery.sent_at ? 'sent' : 'unsent'),
                )
              }}
            </h3>
            <p>{{ t('profile.deliveryHint') }}</p>
            <template v-if="delivery.sent_at">
              <strong>{{ t('profile.last') }} · {{ date(delivery.sent_at) }}</strong>
              <p v-if="delivery.source">{{ t('profile.source_' + delivery.source) }}</p>
              <dl v-if="delivery.values" class="facts">
                <div v-for="key in ['speaker', 'headphones'] as const">
                  <dt>{{ t(key) }}</dt>
                  <dd>{{ (delivery.values[key] + 1) * 25 }} %</dd>
                </div>
                <div>
                  <dt>{{ t('led') }}</dt>
                  <dd>{{ t(['on', 'off', 'dimmed'][delivery.values.led]) }}</dd>
                </div>
                <div v-for="key in ['skip', 'reverse'] as const">
                  <dt>{{ t(key) }}</dt>
                  <dd>{{ t(delivery.values[key] ? 'on' : 'off') }}</dd>
                </div>
                <div v-for="key in ['field2', 'field6'] as const">
                  <dt>{{ t('profile.' + key) }}</dt>
                  <dd>{{ delivery.values[key] }}</dd>
                </div>
              </dl>
            </template>
            <Button
              :disabled="dirty || delivery.pending || !latest.enabled"
              variant="outline"
              @click="send('sync')"
              ><RefreshCw />{{ t('profile.request') }}</Button
            >
            <p v-if="dirty">{{ t('profile.pendingChanges') }}</p>
          </template>
          <div class="inline-actions">
            <Button type="submit" :disabled="invalid || !dirty"><Check />{{ t('save') }}</Button>
            <Button type="button" variant="ghost" @click="confirmReset = true"
              ><RotateCcw />{{ t('boxReset') }}</Button
            >
          </div>
        </template>
        <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
      </fieldset>
    </form>
  </Modal>
</template>
