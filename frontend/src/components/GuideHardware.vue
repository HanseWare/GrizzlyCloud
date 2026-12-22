<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ArrowUpRight, RotateCcw } from 'lucide-vue-next'
import Cc3200Check from './Cc3200Check.vue'
import { useVersionChecks } from '../versionChecks'
import { hardware, identifyBox, references as links, type Exterior, type Evidence } from '../guide'
const checks = useVersionChecks()
const { locale } = useI18n()
const tr = (de: string, en: string) => (locale.value === 'de' ? de : en)
const exterior = ref<Exterior>('unknown')
const evidence = ref<Evidence>('unknown')
watch(exterior, () => {
  evidence.value = 'unknown'
})
const matches = computed(() => identifyBox(exterior.value, evidence.value))
</script>

<template>
  <div class="bc-cols">
    <section class="panel fields">
      <div>
        <h2>{{ tr('Box bestimmen', 'Identify a speaker') }}</h2>
        <p>
          {{
            tr(
              'Vergleiche zuerst die äußeren Merkmale. Die Auswahl bleibt in diesem Tab. Seriennummer, Farbe und Produktionsland reichen zur Bestimmung der Platine nicht aus.',
              'Start with the exterior. Your selection stays in this tab. The serial number, colour and country of manufacture cannot establish the board revision.',
            )
          }}
        </p>
      </div>
      <label
        >{{ tr('Welches Merkmal passt?', 'Which description fits?') }}
        <select v-model="exterior">
          <option value="unknown">{{ tr('Unklar oder abweichend', 'Unsure or different') }}</option>
          <option value="dock">
            {{ tr('Ladestation und einzelne LED', 'Charging station and single LED') }}
          </option>
          <option value="ring">
            {{ tr('USB-C und umlaufender Leuchtring', 'USB-C and full light ring') }}
          </option>
          <option value="small">
            {{
              tr(
                'Kleines Gehäuse, klare Plattform, kleines Licht',
                'Small case, clear platform, small light',
              )
            }}
          </option>
        </select>
      </label>
      <label v-if="exterior === 'dock'"
        >{{
          tr('Falls bekannt, Hauptchip oder WLAN-Hersteller', 'If known, main chip or Wi-Fi vendor')
        }}
        <select v-model="evidence">
          <option value="unknown">{{ tr('Unbekannt', 'Unknown') }}</option>
          <option value="ti">Texas Instruments</option>
          <option value="espressif">Espressif</option>
          <option value="cc3200">CC3200 / CC3200R1</option>
          <option value="cc3235">CC3235 / CC3235S</option>
          <option value="esp32">ESP32 / ESP32-S3</option>
          <option value="tb2">MIMXRT1061</option>
        </select>
      </label>
      <div class="result" aria-live="polite">
        <h3>
          {{
            matches.length
              ? tr('Mögliche Zuordnung', 'Likely match')
              : tr('Keine sichere Zuordnung', 'No reliable match')
          }}
        </h3>
        <div v-for="item in matches" :key="item">{{ hardware[item] }}</div>
        <p v-if="!matches.length">
          {{
            tr(
              'Prüfe die Modellübersicht des Herstellers. Öffne das Gehäuse bei widersprüchlichen Angaben nicht.',
              'Check the manufacturer’s model guide. Leave the housing closed if the evidence conflicts.',
            )
          }}
        </p>
        <p v-else-if="matches.length > 1">
          {{
            tr(
              'Ein bekannter WLAN-Hersteller kann die Auswahl eingrenzen. Ein Foto der Hauptchip-Aufschrift hilft bei der Unterscheidung der TI-Varianten.',
              'A known Wi-Fi vendor may narrow the list. A photo of the main chip marking can distinguish the TI variants.',
            )
          }}
        </p>
        <p v-else>
          {{
            tr(
              'Die Zuordnung ist ein Hinweis. Sie bestätigt keine Kompatibilität mit GrizzlyCloud.',
              'This is an identification aid. It does not establish GrizzlyCloud compatibility.',
            )
          }}
        </p>
      </div>
      <button class="text-action" @click="exterior = 'unknown'">
        <RotateCcw />{{ tr('Neu beginnen', 'Start over') }}
      </button>
    </section>
    <section class="panel">
      <h2>{{ tr('Generationen und Platinen', 'Generations and boards') }}</h2>
      <div class="bc-line" v-for="(label, id) in hardware" :key="id">
        <strong>{{ label }}</strong>
        <small>{{
          {
            cc3200: 'CC3200R1',
            cc3235: 'CC3235S',
            esp32: 'ESP32-S3',
            tb2: 'MIMXRT1061',
            lite: tr('Eigene Bauform', 'Separate model'),
          }[id]
        }}</small>
      </div>
      <p>
        {{
          tr(
            'V2 bezeichnet hier eine Platinenrevision der ersten Generation. Die Toniebox 2 hat eine eigene Hardwareplattform.',
            'V2 here means a first-generation board revision. Toniebox 2 uses a separate hardware platform.',
          )
        }}
      </p>
      <a
        v-for="[url, label] in [
          [links.generation, tr('tonies · Modellübersicht', 'tonies · Model guide')],
          [links.charging, tr('tonies · Ladeanschlüsse', 'tonies · Charging')],
          [links.faq, 'RevvoX · FAQ'],
          [links.markings, tr('RevvoX · Chip-Aufschriften', 'RevvoX · Chip markings')],
          [links.boards, tr('RevvoX · Platinenfotos', 'RevvoX · Board photos')],
          [links.tb2, 'RevvoX · Toniebox 2'],
        ]"
        :key="url"
        class="bc-line"
        :href="url"
        rel="noopener noreferrer"
        target="_blank"
        >{{ label }}<ArrowUpRight
      /></a>
    </section>
  </div>
  <Cc3200Check v-if="checks.cfw && matches.length === 1 && matches[0] === 'cc3200'" />
  <RouterLink
    v-else-if="!checks.cfw && matches.length === 1 && matches[0] === 'cc3200'"
    class="accent"
    to="/interface"
    >{{ tr('Lokale Hackiebox-Prüfung aktivieren', 'Enable local Hackiebox check') }} →</RouterLink
  >
  <section class="panel">
    <h2>{{ tr('Gehäuse öffnen', 'Opening the housing') }}</h2>
    <p>
      {{
        tr(
          'Für die Katalog- und Medienverwaltung bleibt die Box geschlossen. Prüfe bei einem Defekt zuerst die Reparaturmöglichkeiten. Die folgenden Hinweise gelten ausschließlich für die Toniebox 1.',
          'Leave the speaker closed for catalog and media management. Check repair options first if it is faulty. These notes apply exclusively to Toniebox 1.',
        )
      }}
    </p>
    <details v-if="exterior === 'dock' && matches.length">
      <summary>
        {{ tr('Toniebox 1 · Sichtprüfung vorbereiten', 'Toniebox 1 · Prepare for a visual check') }}
      </summary>
      <ol>
        <li>
          {{
            tr(
              'Nur für Erwachsene mit Reparaturerfahrung. Nimm die Box von der Ladestation, trenne alle Kabel und warte, bis sie ausgeschaltet ist. Der Akku bleibt angeschlossen.',
              'For adults with repair experience. Remove the speaker from the charging station, disconnect all cables and wait for it to turn off. The battery remains connected.',
            )
          }}
        </li>
        <li>
          {{
            tr(
              'Stelle die Box aufrecht auf eine ebene, griffige Fläche. Halte die Bodenplatte fest und drehe das Gehäuse von oben gesehen leicht gegen den Uhrzeigersinn. Bei Widerstand stoppen.',
              'Stand the speaker upright on a flat, non-slip surface. Hold the base still and gently turn the housing anticlockwise as viewed from above. Stop if it resists.',
            )
          }}
        </li>
        <li>
          {{
            tr(
              'Hebe die gelöste Bodenplatte ab. Löse die einzelne Kreuzschlitzschraube mit PH1 und hebe den Einsatz vorsichtig aus dem Schaumstoff. Ziehe nicht an Kabeln. Berühre keine elektrischen Kontakte.',
              'Lift off the released plate. Remove the single PH1 screw and carefully lift the insert out of the foam. Avoid pulling wires or touching contacts.',
            )
          }}
        </li>
        <li>
          {{
            tr(
              'Vergleiche nur sichtbare Aufschriften mit den Platinenfotos. Bleibt die Beschriftung verdeckt, lass sie im Fachbetrieb prüfen. Vor der Nutzung wieder vollständig und sicher verschließen.',
              'Compare visible markings with the board photos. If markings remain hidden, ask a repair specialist. Reassemble and secure the case fully before use.',
            )
          }}
        </li>
      </ol>
      <a class="bc-line" :href="links.opening" target="_blank" rel="noopener noreferrer"
        >iFixit · {{ tr('Bilder zu Schritt 1–4', 'Photos for steps 1–4') }}<ArrowUpRight
      /></a>
    </details>
    <p v-else>
      {{
        tr(
          'Wähle oben eine eindeutige Toniebox 1 mit Ladestation, um die Hinweise anzuzeigen. Bei anderen Bauformen wende dich an den Reparaturservice.',
          'Select a matching first-generation speaker with charging station above to view the notes. For other models contact a repair service.',
        )
      }}
    </p>
    <a class="bc-line" :href="links.repair" target="_blank" rel="noopener noreferrer"
      >RevvoX · {{ tr('Reparaturforum', 'Repair forum') }}<ArrowUpRight
    /></a>
  </section>
</template>
<style scoped>
.fields {
  align-content: start;
}
.result {
  border-radius: 14px;
  background: var(--field);
  padding: 16px;
  line-height: 1.75;
}
details {
  margin-top: 1rem;
}
ol {
  list-style: decimal;
  padding-left: 1.3rem;
  line-height: 1.6;
}
li + li {
  margin-top: 0.6rem;
}
</style>
