<script setup lang="ts">
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { inspectBattery, releaseStatus, knownBuilds } from '../versionChecks'
const { locale } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const matches = ref<boolean>()
const build = ref('')
const status = computed(() => releaseStatus(build.value))
let token = 0
async function select(input: HTMLInputElement) {
  const revision = ++token
  matches.value = undefined
  const file = input.files?.[0]
  if (!file) return
  const ok = await inspectBattery(file)
  if (token === revision) matches.value = ok
}
</script>
<template>
  <section class="panel fields">
    <div>
      <h2>CC3200 · Hackiebox</h2>
      <p>
        {{
          tr(
            'Prüfe eine bereits gespeicherte Batteriestatistik oder vergleiche einen bekannten Release-Namen. Alles bleibt im Browser. Es gibt keine Verbindung zur Box.',
            'Check a previously saved battery report or compare a known release tag. Everything stays in this browser. No connection to the speaker is made.',
          )
        }}
      </p>
    </div>
    <div class="paired">
      <div>
        <label
          >{{ tr('Batteriestatistik', 'Battery statistics') }} · JSON · 4 KiB
          <input
            type="file"
            accept=".json,application/json"
            @change="select($event.target as HTMLInputElement)"
          />
        </label>
        <p v-if="matches !== undefined" role="status">
          {{
            matches
              ? tr(
                  'Das Format passt zur Hackiebox-Firmware. Es belegt weder die installierte Version noch den aktuellen Zustand der Box.',
                  'The format matches Hackiebox firmware. It cannot verify the installed version or current device state.',
                )
              : tr(
                  'Unbekanntes Format. Prüfe, ob die Datei nur die Batteriestatistik enthält.',
                  'Unrecognised format. Check that the file contains only battery statistics.',
                )
          }}
        </p>
      </div>
      <div>
        <label
          >{{ tr('Bekannter Release-Name', 'Known release tag') }}
          <input v-model.trim="build" type="text" maxlength="32" placeholder="nightly-20220501" />
        </label>
        <p v-if="build" role="status">
          {{
            status === 'older'
              ? tr(
                  'Älter als der Vergleichsstand. Prüfe die Versionshinweise, bevor du Änderungen planst.',
                  'Older than the reference build. Review the release notes before planning changes.',
                )
              : status === 'baseline'
                ? tr(
                    'Entspricht dem lokalen Vergleichsstand.',
                    'Matches the local reference build.',
                  )
                : tr(
                    'Release unbekannt. Prüfe die genaue Bezeichnung in den Versionshinweisen.',
                    'Unknown release. Check the exact tag in the release notes.',
                  )
          }}
        </p>
        <small>{{ tr('Lokaler Vergleichsstand', 'Local reference') }} · {{ knownBuilds[0] }}</small>
      </div>
    </div>
    <a
      target="_blank"
      rel="noopener noreferrer"
      class="accent"
      href="https://github.com/toniebox-reverse-engineering/hackiebox_cfw/releases"
      >Hackiebox · {{ tr('Versionshinweise', 'Release notes') }} ↗</a
    >
  </section>
</template>
