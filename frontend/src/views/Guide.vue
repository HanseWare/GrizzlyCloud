<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { computed } from 'vue'
import { ArrowUpRight, ArrowRight } from 'lucide-vue-next'
import { useRoute } from 'vue-router'
import GuideHardware from '../components/GuideHardware.vue'
import GuideSupport from '../components/GuideSupport.vue'
import { references } from '../guide'
const route = useRoute()
const tabs = {
  start: ['Erste Schritte', 'Get started'],
  hardware: ['Box bestimmen', 'Identify a speaker'],
  support: ['FAQ & Support', 'FAQ & support'],
  community: ['Mitmachen', 'Contribute'],
}
const active = computed(() =>
  typeof route.query.topic === 'string' && Object.hasOwn(tabs, route.query.topic)
    ? route.query.topic
    : 'start',
)
const { locale, t } = useI18n()
const de = computed(() => locale.value === 'de')
</script>
<template>
  <header>
    <h1>{{ t('bcGuide') }}</h1>
  </header>
  <div class="bc-stack">
    <nav class="bc-fields guide-topics" :aria-label="t('bcGuide')">
      <RouterLink
        v-for="(label, id) in tabs"
        :key="id"
        :aria-current="id === active ? 'page' : undefined"
        :to="{ path: '/guide', query: id === 'start' ? {} : { topic: id } }"
        >{{ label[de ? 0 : 1] }}</RouterLink
      >
    </nav>
    <GuideHardware v-if="active === 'hardware'" />
    <GuideSupport v-else-if="active === 'support'" />
    <div v-else-if="active === 'community'" class="bc-cols">
      <section class="panel">
        <h2>{{ de ? 'Zum Figurenkatalog beitragen' : 'Contribute to the catalog' }}</h2>
        <p>
          {{
            de
              ? 'Prüfe zuerst Artikelnummer, Land, Sprache und Ausgabe anhand der Verpackung. Suche im Projekt tonies-json nach vorhandenen Einträgen.'
              : 'Check the article number, region, language and edition against the packaging. Look for an existing entry in tonies-json.'
          }}
        </p>
        <p>
          {{
            de
              ? 'Nutze die YAML-Quelldaten gemäß Projektanleitung. Lass automatisch erzeugte Dateien und source-yaml unverändert. Bewahre ältere IDs und ergänze nur überprüfte Originaldaten. Selbst erstellte Audio-IDs und alternative Inhalte gehören in den eigenen Katalog.'
              : 'Follow the project’s YAML instructions. Leave generated files and source-yaml unchanged. Preserve older IDs and add verified original metadata only. Keep self-encoded IDs and alternate content in your personal catalog.'
          }}
        </p>
        <RouterLink class="bc-line" to="/models">{{ t('models') }}<ArrowRight /></RouterLink>
        <a class="bc-line" :href="references.catalog" target="_blank" rel="noopener noreferrer"
          >tonies-json · {{ de ? 'Beiträge' : 'Contributions' }}<ArrowUpRight
        /></a>
      </section>
      <section class="panel">
        <h2>{{ de ? 'Übersetzen und testen' : 'Translate and test' }}</h2>
        <p>
          {{
            de
              ? 'Für GrizzlyCloud prüfe dieselbe Aufgabe auf Deutsch und Englisch, in beiden Farbschemata und auf einem schmalen Bildschirm. Beschreibe die Stelle, den bisherigen Text und deinen Vorschlag. Nutze erfundene Beispieldaten.'
              : 'For GrizzlyCloud, test the same task in German and English, in both colour schemes and on a narrow screen. Describe the location, current wording and proposed change. Use fictional examples.'
          }}
        </p>
        <p>
          {{
            de
              ? 'Für das separate TeddyCloud-Webprojekt dient Englisch als Vorlage. Erhalte Platzhalter, prüfe die gepflegten Sprachen und führe vor einem Änderungsvorschlag den Übersetzungstest des Projekts aus.'
              : 'For the separate TeddyCloud web project, use English as the reference. Preserve placeholders, check maintained languages and run its translation check before proposing a change.'
          }}
        </p>
        <RouterLink class="bc-line" to="/interface">{{ t('bcUI') }}<ArrowRight /></RouterLink>
        <a class="bc-line" :href="references.translations" target="_blank" rel="noopener noreferrer"
          >TeddyCloud · {{ de ? 'Übersetzungsleitfaden' : 'Translation guide' }}<ArrowUpRight
        /></a>
      </section>
      <section class="panel">
        <h2>{{ de ? 'Projekte und Mitwirkende' : 'Projects and contributors' }}</h2>
        <p>
          {{
            de
              ? 'GrizzlyCloud ist ein eigenständiges Projekt. Team RevvoX und die Community pflegen das Wiki, TeddyCloud und den öffentlichen Figurenkatalog. Die externen Links öffnen sich erst auf Wunsch.'
              : 'GrizzlyCloud is an independent project. Team RevvoX and the community maintain the wiki, TeddyCloud and the public catalog. External links open on request.'
          }}
        </p>
        <a
          v-for="[url, label] in [
            [
              references.contributors,
              de ? 'TeddyCloud · Mitwirkende' : 'TeddyCloud · Contributors',
            ],
            [references.talks, de ? 'RevvoX · Vorträge und Treffen' : 'RevvoX · Talks and meetups'],
            [references.changes, de ? 'TeddyCloud · Versionen' : 'TeddyCloud · Releases'],
            [
              references.webChanges,
              de ? 'TeddyCloud Web · Änderungen' : 'TeddyCloud Web · Changelog',
            ],
            [
              '/notices.txt',
              de ? 'GrizzlyCloud · Lizenzen der Weboberfläche' : 'GrizzlyCloud · Web UI licences',
            ],
          ]"
          :key="url"
          class="bc-line"
          :href="url"
          target="_blank"
          rel="noopener noreferrer"
          >{{ label }}<ArrowUpRight
        /></a>
      </section>
    </div>
    <div v-else class="bc-cols">
      <section class="panel">
        <h2>{{ de ? 'Eine Box verbinden' : 'Connect a speaker' }}</h2>
        <p>
          {{
            de
              ? 'Prüfe zuerst die Zertifikate und die Standardlautstärke. Ein vorbereitetes Profil ist noch keine Freigabe. Den Gerätezugang schaltest du in der Einrichtung ein.'
              : 'Check credentials and volume defaults first. A prepared profile does not grant access. Turn on device access in the setup.'
          }}
        </p>
        <RouterLink class="bc-line" to="/setup"
          >{{ de ? 'Box Schritt für Schritt einrichten' : 'Set up a speaker step by step'
          }}<ArrowRight
        /></RouterLink>
        <RouterLink
          v-for="(key, path) in {
            certificates: 'bcCerts',
            settings: 'bcSettings',
            devices: 'devices',
            rtnl: 'bcLog',
          }"
          :key="path"
          class="bc-line"
          :to="'/' + path"
          >{{ t(key) }}<ArrowRight
        /></RouterLink>
      </section>
      <section class="panel">
        <h2>{{ de ? 'Audio für eine Figur' : 'Audio for a figure' }}</h2>
        <p>
          {{
            de
              ? 'Importiere Audio, prüfe die Wiedergabe und verknüpfe den Titel mit dem Tag. Ein Katalogbild allein ändert die Wiedergabe nicht.'
              : 'Import audio, check playback and assign the title to a tag. Catalog art alone does not affect playback.'
          }}
        </p>
        <RouterLink
          v-for="(key, path) in {
            encoder: 'encoder',
            player: 'player',
            tags: 'tags',
            catalog: 'catalog',
          }"
          :key="path"
          class="bc-line"
          :to="'/' + path"
          >{{ t(key) }}<ArrowRight
        /></RouterLink>
      </section>
    </div>
    <section v-if="active === 'start'" class="panel">
      <h2>{{ de ? 'Weitere Funktionen' : 'More features' }}</h2>
      <RouterLink class="bc-line" to="/models"
        >{{
          de ? 'Eigene Figuren sichern und wiederherstellen' : 'Back up and restore custom figures'
        }}<ArrowRight
      /></RouterLink>
      <RouterLink class="bc-line" to="/studio"
        >{{ de ? 'Etiketten für Figuren gestalten' : 'Create figure labels' }}<ArrowRight
      /></RouterLink>
      <RouterLink class="bc-line" to="/playlists"
        >{{ de ? 'Playlists und Hörbücher zusammenstellen' : 'Build playlists and audiobooks'
        }}<ArrowRight
      /></RouterLink>
      <RouterLink class="bc-line" to="/plugins"
        >{{ de ? 'Erweiterungen entdecken' : 'Explore plugins' }}<ArrowRight
      /></RouterLink>
    </section>
    <section class="panel">
      <h2>{{ de ? 'Ressourcen' : 'Resources' }}</h2>
      <a
        v-for="(title, url) in {
          '/docs': 'GrizzlyCloud OpenAPI',
          'https://tonies-wiki.revvox.de/': 'RevvoX Wiki',
          'https://forum.revvox.de/': 'RevvoX Forum',
          'https://github.com/toniebox-reverse-engineering/tonies-json': 'Community · tonies-json',
        }"
        :key="url"
        :href="String(url)"
        rel="noopener noreferrer"
        target="_blank"
        class="bc-line"
        >{{ title }}<ArrowUpRight
      /></a>
    </section>
  </div>
</template>

<style scoped>
.guide-topics a {
  padding: 0.65rem 0.95rem;
  border-radius: 12px;
  border: 1px solid var(--line);
  font-weight: 650;
}
.guide-topics a[aria-current='page'],
.guide-topics a:hover {
  background: var(--tint);
  color: var(--accent);
  border-color: var(--accent);
}
</style>
