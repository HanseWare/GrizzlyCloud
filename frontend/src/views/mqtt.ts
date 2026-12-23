import type { Integrations } from '../api'

export type Settings = Integrations & {
  mqtt: {
    controls: boolean
    identification: string
    qos: number | null
    retain_will: boolean
    disable_on_error: boolean
    tls_ca_file: string
    hass_name: string
    hass_id: string
  }
  mqtt_status: {
    client_id: string
    discovery_id: string
    failures: number
    connected_since: string | null
    retry_at: string | null
    error: string | null
    subscription_denied: boolean
  }
}

export const mqttMessages = {
  de: {
    identification: 'MQTT-Client-ID',
    auto: 'Automatisch',
    qos: 'Zustellqualität (QoS)',
    defaultQos: 'Standard (Ereignisse 0, Status 1)',
    qos0: '0 · Höchstens einmal',
    qos1: '1 · Mindestens einmal',
    qos2: '2 · Genau einmal',
    will: 'Verfügbarkeit und letzte Nachricht (Last Will) auf dem Broker speichern',
    disable: 'Bei Fehlern automatische Verbindungsversuche anhalten',
    ca: 'CA-Datei (PEM)',
    caHint:
      'Optionaler Dateiname im Unterordner mqtt-ca des Datenverzeichnisses. Ohne Datei gilt der Systemspeicher. Zertifikatskette und Hostname werden immer geprüft.',
    badCa: 'Die CA-Datei fehlt oder enthält kein gültiges PEM-Zertifikat.',
    plain: 'Ohne TLS werden auch Zugangsdaten im Klartext übertragen.',
    discoveryName: 'Gerätename in Home Assistant',
    discoveryId: 'Installations-ID in Home Assistant',
    discoveryHint:
      'Eine feste ID pro Installation verwenden. Ein Wechsel erstellt neue Entitäten. Discovery veröffentlicht Verbindungsstatus, Wiedergabe, Titel, Bild, Länge, Lautstärke und Ladezustand.',
    controls: 'Box-Einstellungen über MQTT ändern lassen',
    controlsHint:
      'Lautstärkegrenzen, Licht und Bedienung jeder Box erscheinen in Home Assistant. Jeder mit Schreibrecht auf dem Broker kann sie ändern. Die Box übernimmt Änderungen beim nächsten Abgleich.',
    connected: 'Verbunden seit {time}',
    failures: 'Fehlversuche: {count}',
    paused: 'Automatische Verbindungsversuche angehalten.',
    next: 'Nächster Versuch um {time}',
    retry: 'Jetzt erneut verbinden',
    retryFailed: 'Verbindung konnte nicht neu gestartet werden. Bitte Status aktualisieren.',
    denied:
      'Der Broker hat das Abonnement von homeassistant/status abgelehnt. Discovery bleibt gespeichert.',
    problem: {
      tls: 'TLS-Verbindung fehlgeschlagen. Hostname und Zertifikate prüfen.',
      timeout: 'Der Broker hat nicht rechtzeitig geantwortet.',
      rejected: 'Der Broker hat die Verbindung abgelehnt. Client-ID und Zugangsdaten prüfen.',
      connection: 'Broker nicht erreichbar. Adresse und Port prüfen.',
      disconnected: 'Verbindung zum Broker unterbrochen.',
      publish: 'Fehler beim Veröffentlichen der Daten.',
    },
  },
  en: {
    identification: 'MQTT client ID',
    auto: 'Automatic',
    qos: 'Quality of service (QoS)',
    defaultQos: 'Default (events 0, state 1)',
    qos0: '0 · At most once',
    qos1: '1 · At least once',
    qos2: '2 · Exactly once',
    will: 'Retain availability and Last Will messages on the broker',
    disable: 'Pause automatic reconnection on error',
    ca: 'CA file (PEM)',
    caHint:
      'Optional filename in the mqtt-ca subfolder of the data directory. Leave blank for system trust. Certificate chain and hostname verification are always enabled.',
    badCa: 'The CA file is missing or does not contain a valid PEM certificate.',
    plain: 'Without TLS, credentials are also sent in clear text.',
    discoveryName: 'Home Assistant device name',
    discoveryId: 'Home Assistant installation ID',
    discoveryHint:
      'Use a stable ID for each installation. Changing it creates new entities. Discovery publishes connectivity, playback, title, picture, length, volume and charging status.',
    controls: 'Allow speaker settings to be changed over MQTT',
    controlsHint:
      'Volume limits, light and gestures of each speaker appear in Home Assistant. Anyone with write access to the broker can change them. The speaker applies changes on its next sync.',
    connected: 'Connected since {time}',
    failures: 'Failed attempts: {count}',
    paused: 'Automatic reconnection paused.',
    next: 'Next attempt at {time}',
    retry: 'Reconnect now',
    retryFailed: 'Could not retry the connection. Refresh the status.',
    denied: 'The broker denied the homeassistant/status subscription. Discovery remains retained.',
    problem: {
      tls: 'TLS connection failed. Check the hostname and certificates.',
      timeout: 'The broker did not respond in time.',
      rejected: 'The broker rejected the connection. Check the client ID and credentials.',
      connection: 'Cannot reach the broker. Check the host and port.',
      disconnected: 'Connection to the broker lost.',
      publish: 'Failed to publish data.',
    },
  },
}
