<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { useVersionChecks, clientVersion } from '../versionChecks'
import Button from './ui/button/Button.vue'
const checks = useVersionChecks()
const { locale } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
</script>
<template>
  <section class="panel">
    <h2>{{ tr('Versionsprüfungen', 'Version checks') }}</h2>
    <p>
      {{
        tr(
          'Diese Optionen bleiben in diesem Browser und sind vom Einstellungstransfer ausgenommen.',
          'These options stay in this browser and are excluded from settings transfers.',
        )
      }}
    </p>
    <label class="bc-line"
      >{{ tr('Abweichende Webversion ignorieren', 'Ignore web version mismatch')
      }}<input type="checkbox" v-model="checks.ignore"
    /></label>
    <div v-if="!checks.ignore" class="bc-line">
      <div>
        <strong>UI {{ clientVersion }} · API {{ checks.serverVersion || '–' }}</strong>
        <p role="status">
          {{
            checks.busy
              ? tr('Prüfung läuft …', 'Checking …')
              : checks.result === 'unknown'
                ? tr('Kein vollständiger Vergleich verfügbar.', 'Full comparison unavailable.')
                : checks.mismatch
                  ? tr('Die Versionen weichen ab.', 'Versions differ.')
                  : tr('Webversion und Server stimmen überein.', 'Interface and server match.')
          }}
        </p>
      </div>
      <Button variant="outline" :disabled="checks.busy" @click="checks.check">{{
        tr('Jetzt prüfen', 'Check now')
      }}</Button>
    </div>
    <label class="bc-line"
      >{{
        tr(
          'CC3200 · lokale Prüfung auf Hackiebox aktivieren',
          'CC3200 · enable local Hackiebox check',
        )
      }}<input type="checkbox" v-model="checks.cfw"
    /></label>
    <p>
      {{
        tr(
          'Wähle in der Gerätebestimmung den Hauptchip CC3200. Eine vorhandene Statistikdatei wird nur im Browser geprüft.',
          'Select the CC3200 main chip in the identification guide. An existing statistics file is checked only in this browser.',
        )
      }}
    </p>
    <RouterLink class="bc-line accent" to="/guide?topic=hardware"
      >{{ tr('Box bestimmen', 'Identify a speaker') }} →</RouterLink
    >
  </section>
</template>
