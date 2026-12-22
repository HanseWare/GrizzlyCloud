import { expect, it } from 'vitest'
import { h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import AudioIdWarning from './components/AudioIdWarning.vue'

const original = { id: 'one', audio_id: 0 }
const replacement = { id: 'two', audio_id: 0 }

it('warns in either language before replacing a title with the same audio ID', async () => {
  for (const de of [true, false]) {
    const html = await renderToString(
      h(AudioIdWarning, { previous: original, next: replacement, de }),
    )
    expect(html).toContain('role="alert"')
    expect(html).toContain(de ? 'Audio-ID 0' : 'audio ID 0')
    expect(html).toContain(de ? 'bisherigen Titel' : 'previous title')
  }
})

it('allows a new tag, unlinking, unchanged title or different audio ID without a warning', async () => {
  for (const props of [
    { next: replacement },
    { previous: original },
    { previous: original, next: { ...original } },
    { previous: original, next: { ...replacement, audio_id: 9 } },
  ]) {
    expect(await renderToString(h(AudioIdWarning, { ...props, de: false }))).not.toContain(
      'role="alert"',
    )
  }
})
