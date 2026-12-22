import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'

function notices(): Plugin {
  return {
    name: 'include-third-party-notices',
    generateBundle(_, bundle) {
      // Account for CSS and fonts separately, then use the exact installed copy
      // of each package that contributed JavaScript to the production chunks.
      const packages = new Set([
        'node_modules/@fontsource-variable/manrope',
        'node_modules/tailwindcss',
      ])
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        for (const [id, module] of Object.entries(chunk.modules)) {
          if (!module.renderedLength) continue
          const path = id.replaceAll('\\', '/').replace(/^\0/, '')
          const dir = path.match(/^.*\/node_modules\/(?:@[^/]+\/)?[^/]+/)?.[0]
          if (dir) packages.add(dir)
        }
      }
      const swagger = join('node_modules', 'swagger-ui-dist')
      for (const name of [
        'swagger-ui-bundle.js',
        'swagger-ui.css',
        'swagger-ui-bundle.js.LICENSE.txt',
        'LICENSE',
        'NOTICE',
      ]) {
        this.emitFile({
          type: 'asset',
          fileName: 'swagger/' + name,
          source: readFileSync(join(swagger, name), 'utf8'),
        })
      }
      const source = [...packages]
        .map((dir) => {
          const { name, version, license } = JSON.parse(
            readFileSync(join(dir, 'package.json'), 'utf8'),
          )
          const files = readdirSync(dir)
            .filter((path) => /^(licen[sc]e|notice|copyrightnotice)(\.md|\.txt)?$/i.test(path))
            .sort()
          if (!files.some((file) => /^licen[sc]e/i.test(file))) {
            throw new Error('Missing license for ' + name + '@' + version)
          }
          return [
            name + '@' + version + ' (' + license + ')',
            ...files.map((file) => readFileSync(join(dir, file), 'utf8')),
          ].join('\n\n')
        })
        .sort()
        .join('\n\n---\n\n')
      this.emitFile({ type: 'asset', fileName: 'notices.txt', source })
    },
  }
}
import tailwind from '@tailwindcss/vite'
export default defineConfig({
  plugins: [vue(), tailwind(), notices()],
  server: { proxy: { '/api': 'http://127.0.0.1:8787', '/login': 'http://127.0.0.1:8787' } },
})
