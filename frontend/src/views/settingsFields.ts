import { Headphones, RadioTower, Disc3, BookOpen, ServerCog } from 'lucide-vue-next'
export type Value = boolean | number
export type SettingsData = {
  defaults: Record<string, Value>
  values: Record<string, Value>
  limits: Record<string, [number, number]>
  facts: Record<string, Value>
  revision: string
}

export function describeSettings(german: boolean) {
  const t = (de: string, en: string) => (german ? de : en)
  const volume = ['25 %', '50 %', '75 %', '100 %']
  const f = (
    key: string,
    tier: number,
    de: string,
    en: string,
    hintDE = '',
    hintEN = '',
    options?: string[],
  ) => ({ key, tier, label: t(de, en), hint: t(hintDE, hintEN), options })
  return [
    {
      title: t('Box-Vorgaben', 'Box defaults'),
      icon: Headphones,
      note: t(
        'Eigene Werte einer Box haben Vorrang. Die Übernahme erfolgt beim nächsten Abgleich.',
        'Individual box values take priority. Changes take effect at the next sync.',
      ),
      rows: [
        f('speaker', 0, 'Lautsprecher', 'Speaker', 'Maximale Lautstärke', 'Maximum volume', volume),
        f(
          'headphones',
          0,
          'Kopfhörer',
          'Headphones',
          'Maximale Lautstärke',
          'Maximum volume',
          volume,
        ),
        f('led', 0, 'Status-LED', 'Status LED', '', '', [
          t('Ein', 'On'),
          t('Aus', 'Off'),
          t('Gedimmt', 'Dimmed'),
        ]),
        f('skip', 0, 'Kapitelwechsel erlauben', 'Allow chapter skipping'),
        f('reverse', 0, 'Klopfrichtung umkehren', 'Reverse tap direction'),
        f(
          'override_cloud',
          1,
          'Lokale Einstellungen bevorzugen',
          'Prefer local settings',
          'Ausgeschaltet übernimmt die Box gültige Cloud-Vorgaben, sofern der Cloud-Zugriff bereits erlaubt ist.',
          'When disabled, the box uses valid upstream settings if cloud access is already allowed.',
        ),
        f(
          'override_fields',
          2,
          'Protokollfelder überschreiben',
          'Override protocol fields',
          'Experimentell. Deaktiviert sendet der Server die Werte 7 und 1.',
          'Experimental. When disabled, the server sends 7 and 1.',
        ),
        f(
          'field2',
          2,
          'Feld 2',
          'Field 2',
          'Freshness-Antwort · Bedeutung unbekannt',
          'Freshness response · meaning unknown',
        ),
        f(
          'field6',
          2,
          'Feld 6',
          'Field 6',
          'Freshness-Antwort · Bedeutung unbekannt',
          'Freshness response · meaning unknown',
        ),
      ],
    },
    {
      title: 'Toniebox 2 · MQTT',
      icon: RadioTower,
      note: t(
        'Experimentell. Separate MQTT-Verbindung für die Box erforderlich.',
        'Experimental. Requires a separate MQTT bridge for the speaker.',
      ),
      rows: [
        f('baby_mode', 1, 'Babymodus', 'Baby mode'),
        f('lightring_brightness', 1, 'Helligkeit des Lichtrings (%)', 'Light ring brightness (%)'),
      ],
    },
    {
      title: t('Medienimport', 'Media import'),
      icon: Disc3,
      note: t(
        'Gilt für neue Audiokonvertierungen. Vorhandene Titel bleiben unverändert.',
        'Applies to new audio conversions. Existing titles stay unchanged.',
      ),
      rows: [
        f(
          'cache_to_library',
          1,
          'Cache in Mediathek übernehmen',
          'Copy cache into library',
          'Neue vollständige V2-Downloads bleiben nach dem Leeren des Caches als Titel erhalten. Zuordnungen bleiben unverändert.',
          'Keep new complete V2 downloads as library titles even after clearing the cache. Tag assignments stay unchanged.',
        ),
        f(
          'import_metadata',
          0,
          'Eingebettete Metadaten',
          'Embedded metadata',
          'Titel, Interpret und Album übernehmen. Manuell eingegebene Titel haben Vorrang.',
          'Import title, artist and album. Manually entered titles take priority.',
        ),
        f(
          'import_artwork',
          0,
          'Eingebettete Cover',
          'Embedded artwork',
          'Beim Import das erste verfügbare Bild speichern.',
          'Save the first available image during import.',
        ),
      ],
    },
    {
      title: t('Figurenkatalog', 'Figure catalog'),
      icon: BookOpen,
      note: t(
        'Beide Optionen können externe Verbindungen auslösen.',
        'Both options can initiate external connections.',
      ),
      rows: [
        f(
          'online_covers',
          0,
          'Cover online laden',
          'Fetch covers online',
          'Fehlende Bilder beim Anzeigen abrufen und lokal speichern.',
          'Download missing pictures on demand and cache them locally.',
        ),
        f(
          'auto_update_hours',
          1,
          'Katalogintervall (h)',
          'Catalog interval (h)',
          '0 deaktiviert die automatische Aktualisierung.',
          'Set to 0 to disable automatic updates.',
        ),
      ],
    },
    {
      title: t('Aktivität', 'Activity'),
      icon: RadioTower,
      note: '',
      rows: [
        f(
          'online_seconds',
          1,
          'Online-Zeitfenster (s)',
          'Online window (s)',
          'So lange bleibt eine Box nach dem letzten Kontakt online.',
          'How long a box stays online after the last contact.',
        ),
        f(
          'mark_device_listened',
          0,
          'Bei Wiedergabestart auf der Box als gehört markieren',
          'Mark as listened when the speaker starts playback',
          'Die Box muss für denselben Tag innerhalb von 30 Sekunden den Start und die passende, eindeutige Audio-ID melden. Private Hörpositionen bleiben erhalten.',
          'The speaker must report playback start and the matching unique audio ID for the same tag within 30 seconds. Personal listening positions are preserved.',
        ),
        f(
          'heartbeat_seconds',
          2,
          'Mindestabstand für Lebenszeichen (s)',
          'Heartbeat interval (s)',
          'Muss kürzer als das Online-Zeitfenster sein.',
          'Must be shorter than the online window.',
        ),
        f(
          'history_length',
          1,
          'Ereignisverlauf',
          'Event history',
          'Beim Verkleinern löscht der Server ältere Ereignisse ab dem nächsten Eintrag.',
          'Reducing this limit deletes older events on the next entry.',
        ),
      ],
    },
    {
      title: t('Server', 'Server'),
      icon: ServerCog,
      note: t(
        'Diese Angaben stammen aus der Startkonfiguration und dem laufenden Dienst.',
        'These values come from startup configuration and the running service.',
      ),
      rows: [
        f('accounts', 0, 'Anmeldung eingerichtet', 'Sign-in configured'),
        f('listening', 0, 'Box-Server aktiv', 'Box listener active'),
        f('cloud_enabled', 1, 'Cloud-Weiterleitung aktiv', 'Cloud forwarding active'),
        f('cloud_profiles', 1, 'Konfigurierte Cloud-Profile', 'Configured cloud profiles'),
        f('admin_port', 1, 'Verwaltungsport', 'Admin port'),
        f(
          'device_port',
          1,
          'Box-Port',
          'Device port',
          '0 bei nicht konfiguriertem Box-Server.',
          '0 if no box server is configured.',
        ),
        f(
          'client_auth_required',
          1,
          'Client-Zertifikat erforderlich',
          'Client certificate required',
        ),
        f('container', 2, 'Container-Modus', 'Container mode'),
        f('web', 2, 'Weboberfläche bereitgestellt', 'Web app available'),
      ],
    },
  ]
}
