import { useI18n } from 'vue-i18n'

type Match = 'digest' | 'audio_id' | 'folder' | 'title' | 'ambiguous' | 'missing' | 'blocked'
export type TapTrack = {
  media_id: string | null
  name: string
  filename: string
  match: Match | 'manual'
}
export type TapPreview = { name: string; tracks: TapTrack[] }

const labels = {
  open: ['TAP importieren', 'Import TAP'],
  read: ['TAP wird geprüft …', 'Checking TAP…'],
  save: ['TAP exportieren', 'Export TAP'],
  preview: ['TAP-Vorschau', 'Preview TAP'],
  hint: [
    'Prüfe die Quellen. Nur lokale Titel werden verwendet. Externe Adressen und Cache-Pfade werden ignoriert. Erst beim Zusammenstellen entsteht eine neue TAF-Datei.',
    'Review the sources. Only local tracks are used. External addresses and cache paths are ignored. Creating the collection produces a new TAF file.',
  ],
  invalid: [
    'Ungültige TAP-Datei. Wähle eine UTF-8-Datei mit 1 bis 99 Einträgen und maximal 256 KiB.',
    'Invalid TAP file. Choose a UTF-8 file with 1 to 99 entries, up to 256 KiB.',
  ],
  failed: ['Die TAP-Datei konnte nicht geladen werden.', 'Could not load the TAP file.'],
  unavailable: [
    'Für den TAP-Export fehlen Quelltitel. Du kannst weiterhin die fertige TAF-Datei herunterladen.',
    'Some sources are missing for TAP export. You can still download the compiled TAF file.',
  ],
  exported: [
    'Die TAP-Datei enthält nur Verweise. Lege die Quelldateien in der Zielbibliothek unter den angegebenen lib://-Pfaden ab.',
    'The TAP file contains references only. Place the source files at the listed lib:// paths in the destination library.',
  ],
  digest: ['Dateikennung', 'File digest'],
  audio_id: ['Audio-ID', 'Audio ID'],
  folder: ['Ordner und Titel', 'Folder and title'],
  title: ['Titel', 'Title'],
  manual: ['Manuell zugeordnet', 'Manually matched'],
  ambiguous: ['Mehrere Treffer', 'Multiple matches'],
  missing: ['Kein Treffer', 'No match'],
  blocked: ['Externe oder unsichere Quelle', 'External or unsafe source'],
  review: ['Ersetze oder entferne offene Quellen', 'Replace or remove unresolved sources'],
  replace: ['Quelle wählen', 'Choose source'],
  selecting: ['Quelle auswählen für Kapitel', 'Select a source for chapter'],
  chapter: ['Kapitelname', 'Chapter title'],
  listen: ['Quelle anhören', 'Listen to source'],
  source: ['Quelle', 'Source'],
} as const

export function usePlaylists() {
  const { locale } = useI18n()
  return (key: keyof typeof labels) => labels[key][locale.value === 'de' ? 0 : 1]
}
