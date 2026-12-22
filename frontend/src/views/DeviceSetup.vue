<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { CheckCircle2, Download, Power, RefreshCw, Trash2, Upload } from 'lucide-vue-next'
import Button from '../components/ui/button/Button.vue'
import { api, ApiError, type Diagnostics } from '../api'
import { screenPublic } from '../publicCertificate'
import { useLibrary } from '../store'

type Speaker = { id: string; name: string; fingerprint: string; valid_to: string }
type State = {
  managed: boolean
  password: boolean
  allowed: boolean
  authority: boolean
  imported: boolean
  enabled: boolean
  listening: boolean
  host: string
  port: number
  addresses: string[]
  boxes: Speaker[]
  error: string | null
}
const { locale } = useI18n()
const l = (de: string, en: string) => (locale.value === 'de' ? de : en)
const library = useLibrary()
const state = ref<State>()
const info = ref<Diagnostics>()
const busy = ref('')
const error = ref('')
const password = ref('')
const newInstall = ref(false)
const source = ref<'new' | 'existing'>('new')
type Part = 'ca' | 'certificate' | 'key'
const parts: [Part, string][] = [
  ['ca', 'ca-root.pem'],
  ['certificate', 'teddy-cert.pem'],
  ['key', 'teddy-key.pem'],
]
const files = ref<Partial<Record<Part, { name: string; data: string }>>>({})
// The import contains a private key and must not cross the network in clear text.
const secure = window.isSecureContext
const name = ref('')
const certificate = ref('')
const filename = ref('')
const host = ref('')
const port = ref(443)
const removing = ref('')
const date = (value: string) =>
  new Date(value).toLocaleString(locale.value, { dateStyle: 'medium', timeStyle: 'short' })
const editable = computed(() => !!state.value?.managed && state.value.allowed)
const locked = computed(
  () => !!busy.value || !editable.value || (state.value!.password && !password.value),
)
const connected = computed(() => state.value?.listening && !!info.value?.last_authenticated_at)

const messages: Record<string, [string, string]> = {
  no_speaker: ['Gib zuerst eine Box frei (Schritt 3).', 'Allow a speaker first (step 3).'],
  no_authority: [
    'Richte zuerst die Zertifikate ein (Schritt 1).',
    'Set up certificates first (step 1).',
  ],
  authority_incomplete: [
    'Im Ordner device-certs fehlt etwas oder es passt nicht zusammen. Spiele deine Sicherung ein.',
    'The device-certs folder is incomplete or mismatched. Restore your backup.',
  ],
  port_in_use: [
    'Der Port ist schon belegt, zum Beispiel durch TeddyCloud oder einen Webserver. Beende das andere Programm oder nimm eine andere Adresse.',
    'The port is in use, for example by TeddyCloud or a web server. Stop the other program or use another address.',
  ],
  port_denied: [
    'Das Betriebssystem erlaubt diesen Port nicht. Prüfe die Rechte von GrizzlyCloud.',
    'The operating system denied this port. Check the permissions of GrizzlyCloud.',
  ],
  address_unavailable: [
    'Diese Adresse gehört nicht zu diesem Gerät. Wähle eine aus der Liste.',
    'This address does not belong to this device. Choose one from the list.',
  ],
  address_invalid: ['Das ist keine gültige IP-Adresse.', 'This is not a valid IP address.'],
  address_public: [
    'Nur private Adressen aus dem Heimnetz sind erlaubt.',
    'Only private home network addresses are allowed.',
  ],
  port_failed: ['Der Port konnte nicht geöffnet werden.', 'The port could not be opened.'],
  upstream_config: [
    'Die private Cloud-Konfiguration oder ihre Dateien sind ungültig oder nicht lesbar. Prüfe GRIZZLYCLOUD_UPSTREAM_CONFIG.',
    'The private cloud configuration or its files are invalid or unreadable. Check GRIZZLYCLOUD_UPSTREAM_CONFIG.',
  ],
  certificate_invalid: [
    'Das ist kein einzelnes öffentliches Zertifikat. Du brauchst client.der aus der Sicherung der Box, keinen privaten Schlüssel.',
    'This is not a single public certificate. Use client.der from the speaker backup, not a private key.',
  ],
  certificate_not_speaker: [
    'Dieses Zertifikat gehört nicht zu einer Box. Du brauchst client.der, nicht ca.der.',
    'This certificate does not belong to a speaker. Use client.der, not ca.der.',
  ],
  certificate_expired: [
    'Das Zertifikat ist zurzeit nicht gültig.',
    'The certificate is not currently valid.',
  ],
  speaker_known: ['Diese Box ist schon freigegeben.', 'This speaker is already allowed.'],
  speaker_limit: ['Es sind höchstens 32 Boxen möglich.', 'The limit is 32 speakers.'],
  settings_unreadable: [
    'Die Datei device-setup.json im Datenordner ist beschädigt. GrizzlyCloud ändert sie nicht. Spiele eine Sicherung ein oder lösche sie, um neu zu beginnen, und starte neu.',
    'The file device-setup.json in the data folder is damaged. GrizzlyCloud leaves it unchanged. Restore a backup, or delete it to start over, then restart.',
  ],
  import_ca_invalid: [
    'Das ist kein CA-Zertifikat. Du brauchst ca-root.pem oder ca.der.',
    'This is not a CA certificate. Use ca-root.pem or ca.der.',
  ],
  import_certificate_invalid: [
    'Das Serverzertifikat ist nicht lesbar. Du brauchst teddy-cert.pem.',
    'The server certificate is not readable. Use teddy-cert.pem.',
  ],
  import_key_invalid: [
    'Der Serverschlüssel ist nicht lesbar oder mit einem Passwort geschützt. Du brauchst teddy-key.pem.',
    'The server key is not readable or is protected by a password. Use teddy-key.pem.',
  ],
  import_key_mismatch: [
    'Schlüssel und Serverzertifikat gehören nicht zusammen. Nimm beide aus derselben TeddyCloud.',
    'The key does not belong to the server certificate. Take both from the same TeddyCloud.',
  ],
  import_ca_mismatch: [
    'Das Serverzertifikat stammt nicht von dieser CA. Nimm beide aus derselben TeddyCloud.',
    'This CA did not issue the server certificate. Take both from the same TeddyCloud.',
  ],
  import_expired: [
    'Eines der Zertifikate ist zurzeit nicht gültig.',
    'One of the certificates is not currently valid.',
  ],
  import_exists: [
    'Es gibt schon Zertifikate. GrizzlyCloud ersetzt sie nicht.',
    'Certificates already exist. GrizzlyCloud does not replace them.',
  ],
  import_failed: [
    'Die Zertifikate konnten nicht gespeichert werden. Prüfe den Datenordner.',
    'The certificates could not be stored. Check the data folder.',
  ],
  import_insecure: [
    'Der Schlüssel würde unverschlüsselt übertragen. Öffne GrizzlyCloud über HTTPS oder auf dem Gerät selbst über localhost.',
    'The key would be sent unencrypted. Open GrizzlyCloud over HTTPS, or on the device itself through localhost.',
  ],
  import_file: [
    'Die Datei ist leer oder zu groß. Erwartet werden höchstens 16 KB.',
    'The file is empty or too large. The limit is 16 KB.',
  ],
  denied: [
    'Abgelehnt. Prüfe dein Passwort. Nach mehreren Versuchen eine Minute warten.',
    'Denied. Check your password. Wait a minute after several attempts.',
  ],
  failure: [
    'Das hat nicht geklappt. Bitte versuche es erneut.',
    'That did not work. Please try again.',
  ],
}
const text = (code: string) => l(...(messages[code] ?? messages.failure))

function accept(next: State) {
  state.value = next
  host.value ||= next.host
}
async function refresh() {
  const next = await api<State>('/setup/device')
  if (!state.value) port.value = next.port
  accept(next)
  info.value = await api<Diagnostics>('/device/diagnostics')
}
async function run(label: string, action: () => Promise<void>) {
  if (busy.value) return
  busy.value = label
  error.value = ''
  try {
    await action()
  } catch (e) {
    const status = e instanceof ApiError ? e.status : 0
    const code = e instanceof ApiError ? (e.detail ?? '') : e instanceof Error ? e.message : ''
    error.value = code in messages ? code : [403, 429].includes(status) ? 'denied' : 'failure'
  } finally {
    busy.value = ''
  }
}
const send = async (path: string, body: object = {}) =>
  accept(await api<State>('/setup/device/' + path, 'POST', { ...body, current: password.value }))

const createAuthority = () =>
  run('authority', async () => {
    await api('/setup/authority', 'POST', { confirm: 'create-new-ca', current: password.value })
    await refresh()
  })
const encode = (bytes: Uint8Array) =>
  btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(''))
async function pick(part: Part, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  delete files.value[part]
  if (!file) return
  // Independent of run(), so choosing the next file quickly is not ignored.
  error.value = ''
  try {
    if (!file.size || file.size > 16384) throw new Error()
    const data = encode(new Uint8Array(await file.arrayBuffer()))
    files.value[part] = { name: file.name, data }
  } catch {
    error.value = 'import_file'
  }
}
const adopt = () =>
  run('authority', async () => {
    const chosen = files.value
    await send('authority', {
      ca: chosen.ca!.data,
      certificate: chosen.certificate!.data,
      key: chosen.key!.data,
    })
    files.value = {}
  })
async function choose(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  certificate.value = filename.value = ''
  if (!file) return
  await run('file', async () => {
    try {
      if (!file.size || file.size > 65536) throw new Error()
      const bytes = new Uint8Array(await file.arrayBuffer())
      // Private keys are rejected here and never leave the browser.
      screenPublic(bytes)
      certificate.value = encode(bytes)
      filename.value = file.name
    } catch {
      throw new Error('certificate_invalid')
    }
  })
}
const allow = () =>
  run('speaker', async () => {
    await send('speakers', { name: name.value.trim(), certificate: certificate.value })
    name.value = certificate.value = filename.value = ''
    await library.refresh(false)
  })
const withdraw = (box: Speaker) =>
  run('remove', async () => {
    await send('speakers/remove', { fingerprint: box.fingerprint })
    removing.value = ''
  })
const start = () =>
  run('start', async () => {
    await send('start', { host: host.value.trim(), port: port.value })
    await refresh()
  })
const stop = () =>
  run('stop', async () => {
    await send('stop')
    await refresh()
  })

let timer = 0
onMounted(async () => {
  await run('load', refresh)
  timer = window.setInterval(async () => {
    if (busy.value || document.hidden || !state.value?.listening) return
    try {
      info.value = await api<Diagnostics>('/device/diagnostics')
    } catch {
      /* The next poll tries again. */
    }
  }, 3000)
})
onBeforeUnmount(() => window.clearInterval(timer))
</script>
<template>
  <header class="setup-head">
    <h1>{{ l('Box einrichten', 'Set up a speaker') }}</h1>
    <p>
      {{
        l(
          'Verbinde eine Toniebox der ersten Generation (CC3200) mit Custom Firmware direkt mit GrizzlyCloud.',
          'Connect a first-generation Toniebox (CC3200) with custom firmware directly to GrizzlyCloud.',
        )
      }}
    </p>
  </header>
  <p v-if="error" class="alert" role="alert">{{ text(error) }}</p>
  <p v-if="!state && !busy" class="alert" role="alert">{{ text('failure') }}</p>
  <div v-if="state" class="bc-stack" :aria-busy="!!busy">
    <p v-if="!state.managed" class="panel" role="status">
      {{
        l(
          'Der Gerätezugang wird hier über Startoptionen gesteuert. Die Schritte sind nur zur Ansicht. Um sie zu nutzen, starte GrizzlyCloud ohne --device-host und --cert.',
          'Startup options control device access here, so these steps are read-only. To use them, start GrizzlyCloud without --device-host and --cert.',
        )
      }}
    </p>
    <p v-else-if="!state.allowed" class="panel" role="status">
      {{
        l(
          'Für diese Änderungen im Browser brauchst du direkten lokalen Zugriff oder ein Administratorkonto. In Docker genügt ein temporäres Konto. Die Bibliothek und der Offline-Import von TeddyCloud-Zertifikaten funktionieren auch ohne Anmeldung.',
          'These browser changes require a direct local connection or an administrator account. In Docker you can use a temporary account. The library and offline TeddyCloud certificate import work without sign-in.',
        )
      }}
      <RouterLink class="accent" to="/accounts">{{
        l('Zur Web-Anmeldung', 'Go to web sign-in')
      }}</RouterLink>
      ·
      <a
        class="accent"
        href="https://hanseware.github.io/GrizzlyCloud/getting-started/"
        target="_blank"
        rel="noopener noreferrer"
        >{{ l('Docker-Anleitung', 'Docker quickstart') }}</a
      >
    </p>
    <p v-if="state.error && !error" class="alert" role="alert">{{ text(state.error) }}</p>
    <label v-if="state.password && editable" class="panel"
      >{{
        l(
          'Dein aktuelles Passwort (für jede Änderung nötig)',
          'Your current password (needed for every change)',
        )
      }}
      <input v-model="password" type="password" autocomplete="current-password" maxlength="256" />
    </label>

    <section class="panel step" :class="{ done: state.authority }">
      <h2>
        <CheckCircle2 v-if="state.authority" />1.
        {{ l('Zertifikate einrichten', 'Set up certificates') }}
      </h2>
      <p v-if="state.authority">
        {{
          l(
            'Erledigt. Sichere den Ordner device-certs aus dem Datenverzeichnis an einem privaten Ort. Geht er verloren, musst du Schritt 2 für jede Box wiederholen.',
            'Done. Back up the device-certs folder from the data directory in a private place. If you lose it, repeat step 2 for every speaker.',
          )
        }}
      </p>
      <template v-else>
        <p>
          {{
            l('Daran erkennt die Box deinen Server.', 'They let the speaker recognize your server.')
          }}
        </p>
        <fieldset class="source">
          <legend>
            {{
              l('Nutzt deine Box schon TeddyCloud?', 'Does your speaker already use TeddyCloud?')
            }}
          </legend>
          <label class="check"
            ><input v-model="source" type="radio" value="new" :disabled="!editable || !!busy" />{{
              l('Nein, neue Zertifikate erzeugen', 'No, create new certificates')
            }}</label
          >
          <label class="check"
            ><input
              v-model="source"
              type="radio"
              value="existing"
              :disabled="!editable || !!busy"
            />{{
              l(
                'Ja, Zertifikate von TeddyCloud übernehmen',
                'Yes, keep the TeddyCloud certificates',
              )
            }}</label
          >
        </fieldset>
      </template>
      <form v-if="!state.authority && source === 'existing'" class="fields" @submit.prevent="adopt">
        <p>
          {{
            l(
              'An der Box musst du dann nichts ändern. Die drei Dateien liegen bei TeddyCloud im Ordner certs/server. GrizzlyCloud speichert eine Kopie, auch vom privaten Schlüssel, und zeigt ihn nie wieder an.',
              'The speaker then needs no change. The three files are in the certs/server folder of TeddyCloud. GrizzlyCloud stores a copy, including the private key, and never shows the key again.',
            )
          }}
        </p>
        <p v-if="!secure" class="alert" role="alert">{{ text('import_insecure') }}</p>
        <label v-for="[part, label] in parts" :key="part" class="file"
          ><span
            ><Upload :size="18" />{{
              files[part]
                ? label + ': ' + files[part]!.name
                : l(label + ' auswählen', 'Choose ' + label)
            }}</span
          >
          <input
            type="file"
            accept=".pem,.der,.crt,.cer,.key"
            :aria-label="label"
            :disabled="!editable || !!busy || !secure"
            @change="pick(part, $event)"
          />
        </label>
        <Button
          type="submit"
          :disabled="locked || !secure || !files.ca || !files.certificate || !files.key"
          >{{
            busy === 'authority'
              ? l('Wird übernommen …', 'Importing …')
              : l('Zertifikate übernehmen', 'Import certificates')
          }}</Button
        >
      </form>
      <form v-else-if="!state.authority" class="fields" @submit.prevent="createAuthority">
        <label class="check"
          ><input v-model="newInstall" type="checkbox" :disabled="!editable" />{{
            l('Ja, ich möchte neue Zertifikate.', 'Yes, I want new certificates.')
          }}</label
        >
        <Button type="submit" :disabled="locked || !newInstall">{{
          busy === 'authority'
            ? l('Wird erzeugt …', 'Creating …')
            : l('Zertifikate erzeugen', 'Create certificates')
        }}</Button>
      </form>
    </section>

    <section class="panel step">
      <h2>2. {{ l('Box vorbereiten', 'Prepare the speaker') }}</h2>
      <ol>
        <li>
          {{
            l(
              'Sichere zuerst den kompletten Speicher der Box. Darin liegt auch client.der für Schritt 3.',
              'First back up the entire speaker memory. It also contains client.der for step 3.',
            )
          }}
        </li>
        <li v-if="state.imported">
          {{
            l(
              'ca.der ist schon auf der Box, weil du die Zertifikate übernommen hast.',
              'ca.der is already on the speaker because you imported its certificates.',
            )
          }}
        </li>
        <li v-else>
          {{
            l(
              'Kopiere ca.der auf die Box, wie es die Anleitung deiner Custom Firmware beschreibt.',
              'Copy ca.der to the speaker as described for your custom firmware.',
            )
          }}
        </li>
        <li>
          {{
            l(
              'Leite die Serveradressen der Box auf GrizzlyCloud um, zum Beispiel über den DNS-Server im Router. Welche Namen das sind, steht im Wiki.',
              'Point the server names used by the speaker to GrizzlyCloud, for example with your router’s DNS server. The wiki lists the names.',
            )
          }}
        </li>
      </ol>
      <div class="bc-fields">
        <a
          v-if="state.authority"
          class="accent link"
          href="/api/setup/authority/ca.der"
          download="ca.der"
          ><Download :size="18" />{{ l('ca.der speichern', 'Save ca.der') }}</a
        >
        <a
          class="accent"
          href="https://tonies-wiki.revvox.de/"
          target="_blank"
          rel="noopener noreferrer"
          >RevvoX Wiki</a
        >
      </div>
    </section>

    <section class="panel step" :class="{ done: state.boxes.length }">
      <h2>
        <CheckCircle2 v-if="state.boxes.length" />3. {{ l('Box freigeben', 'Allow the speaker') }}
      </h2>
      <p>
        {{
          l(
            'Nur Boxen, deren öffentliches Zertifikat du hier hinterlegst, dürfen sich verbinden. Ein privater Schlüssel wird nicht gebraucht.',
            'Only speakers whose public certificate you add here can connect. No private key is needed.',
          )
        }}
      </p>
      <div v-for="box in state.boxes" :key="box.fingerprint" class="bc-line">
        <div>
          <strong>{{ box.name }}</strong>
          <p>
            <small
              >{{ box.id }} · {{ l('gültig bis', 'valid until') }} {{ date(box.valid_to) }}</small
            >
          </p>
          <p v-if="removing === box.fingerprint">
            {{
              l(
                'Die Box kann sich dann nicht mehr verbinden. Verbundene Boxen werden kurz getrennt.',
                'The speaker will no longer connect. Connected speakers disconnect briefly.',
              )
            }}
          </p>
        </div>
        <div class="bc-fields">
          <template v-if="removing === box.fingerprint">
            <Button :disabled="locked" @click="withdraw(box)">{{
              l('Entfernen', 'Remove')
            }}</Button>
            <Button variant="ghost" @click="removing = ''">{{ l('Abbrechen', 'Cancel') }}</Button>
          </template>
          <Button
            v-else
            variant="ghost"
            :disabled="!editable"
            :aria-label="l('Freigabe entfernen: ', 'Remove access: ') + box.name"
            @click="removing = box.fingerprint"
            ><Trash2
          /></Button>
        </div>
      </div>
      <form class="fields" @submit.prevent="allow">
        <label class="file"
          ><span
            ><Upload :size="18" />{{
              filename || l('client.der auswählen', 'Choose client.der')
            }}</span
          >
          <input
            type="file"
            accept=".der,.pem,.crt,.cer"
            :disabled="!editable || !!busy"
            @change="choose"
          />
        </label>
        <label
          >{{ l('Name der Box', 'Speaker name') }}
          <input
            v-model="name"
            maxlength="80"
            :disabled="!editable"
            :placeholder="l('Kinderzimmer', 'Kids’ room')"
          />
        </label>
        <Button type="submit" :disabled="locked || !certificate || !name.trim()">{{
          l('Box freigeben', 'Allow speaker')
        }}</Button>
      </form>
    </section>

    <section class="panel step" :class="{ done: state.listening }">
      <h2>
        <CheckCircle2 v-if="state.listening" />4. {{ l('Zugang einschalten', 'Turn on access') }}
      </h2>
      <template v-if="state.listening">
        <p role="status">
          {{ l('Eingeschaltet auf', 'On at') }}
          <strong v-if="state.managed">{{ state.host }}:{{ state.port }}</strong>
          <strong v-else>Port {{ info?.port }}</strong
          >.
          <template v-if="state.managed">{{
            l(
              'GrizzlyCloud schaltet ihn auch nach jedem Neustart ein.',
              'GrizzlyCloud also turns it on after every restart.',
            )
          }}</template>
        </p>
        <Button v-if="state.managed" variant="outline" :disabled="locked" @click="stop"
          ><Power />{{ l('Zugang ausschalten', 'Turn off access') }}</Button
        >
      </template>
      <form v-else class="fields" @submit.prevent="start">
        <p>
          {{
            l(
              'Beim ersten Kontakt übernimmt die Box die Lautstärkegrenzen und anderen Werte aus GrizzlyCloud. Prüfe sie vorher.',
              'On first contact the speaker takes its volume limits and other values from GrizzlyCloud. Check them first.',
            )
          }}
          <RouterLink class="accent" to="/devices">{{
            l('Einstellungen der Boxen', 'Speaker settings')
          }}</RouterLink>
        </p>
        <label
          >{{
            l('Adresse dieses Servers im Heimnetz', 'Address of this server on your home network')
          }}
          <input
            v-model="host"
            list="setup-hosts"
            inputmode="decimal"
            maxlength="45"
            :disabled="!editable"
          />
          <datalist id="setup-hosts">
            <option v-for="a in state.addresses" :key="a" :value="a" />
          </datalist>
        </label>
        <label
          >Port
          <input v-model.number="port" type="number" min="1" max="65535" :disabled="!editable" />
        </label>
        <p v-if="port !== 443">
          <small>{{
            l(
              'Die Box verbindet sich immer mit Port 443. Ein anderer Port braucht eine Weiterleitung.',
              'The speaker always connects to port 443. Another port needs forwarding.',
            )
          }}</small>
        </p>
        <Button
          type="submit"
          :disabled="locked || !state.authority || !state.boxes.length || !host.trim() || !port"
          ><Power />{{
            busy === 'start'
              ? l('Wird eingeschaltet …', 'Turning on …')
              : l('Zugang einschalten', 'Turn on access')
          }}</Button
        >
      </form>
    </section>

    <section class="panel step" :class="{ done: connected }">
      <h2>
        <CheckCircle2 v-if="connected" />5. {{ l('Verbindung prüfen', 'Check the connection') }}
      </h2>
      <p v-if="!state.listening">
        {{ l('Schalte zuerst den Zugang ein.', 'Turn on access first.') }}
      </p>
      <div v-else-if="connected" role="status">
        <p>
          {{
            l(
              'Eine freigegebene Box hat sich verbunden, zuletzt',
              'An allowed speaker connected, most recently',
            )
          }}
          {{ date(info!.last_authenticated_at!) }}.
        </p>
        <RouterLink class="accent" to="/tags">{{
          l('Weiter: Figur auflegen und Audio zuweisen', 'Next: place a figure and assign audio')
        }}</RouterLink>
      </div>
      <p v-else role="status">
        <RefreshCw class="animate-spin inline" :size="16" />
        {{
          l(
            'Warte auf die Box. Schalte sie aus und wieder ein.',
            'Waiting for the speaker. Turn it off and on again.',
          )
        }}
      </p>
      <p v-if="info?.last_tls_error && info.last_tls_error_at" class="bc-error">
        {{ l('Letzter abgelehnter Versuch', 'Last rejected attempt') }} ·
        {{ date(info.last_tls_error_at) }} · {{ info.last_tls_error }}.
        {{
          info.last_tls_error === 'CERTIFICATE_VERIFY_FAILED'
            ? l(
                'Das Gerät ist nicht freigegeben. Prüfe client.der in Schritt 3.',
                'The device is not allowed. Check client.der in step 3.',
              )
            : info.last_tls_error.includes('UNKNOWN_CA')
              ? l(
                  'Die Box kennt deinen Server nicht. Prüfe ca.der in Schritt 2.',
                  'The speaker does not know your server. Check ca.der in step 2.',
                )
              : ''
        }}
      </p>
    </section>
  </div>
</template>
<style scoped>
.setup-head {
  flex-wrap: wrap;
}
.setup-head h1 {
  overflow-wrap: normal;
}
.file {
  position: relative;
  justify-self: start;
  max-width: 100%;
}
.file span {
  padding: 11px 16px;
  border: 1px dashed var(--accent);
  border-radius: 12px;
  cursor: pointer;
  overflow-wrap: anywhere;
}
.file input {
  position: absolute;
  inset: 0;
  opacity: 0;
  cursor: pointer;
}
.file:focus-within span {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.step {
  display: grid;
  gap: 12px;
}
.source input {
  flex: none;
  width: 20px;
  height: 20px;
  margin: 0;
}
.source {
  display: grid;
  gap: 8px;
}
.step.done h2 svg {
  color: var(--green);
}
h2,
.link,
.check,
.file span {
  display: flex;
  align-items: center;
  gap: 0.55rem;
}
ol {
  list-style: decimal;
  padding-left: 1.3rem;
  display: grid;
  gap: 8px;
}
.fields :deep(button) {
  justify-self: start;
}
.step > button {
  justify-self: start;
}
</style>
