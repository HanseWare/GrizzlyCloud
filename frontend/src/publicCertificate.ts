// Check the public X.509 envelope before upload. The server independently parses it.
export function screenPublic(bytes: Uint8Array) {
  if (bytes[0] !== 0x30) {
    const pem =
      /^-----BEGIN CERTIFICATE-----\s+([a-zA-Z0-9+/=\r\n]+)-----END CERTIFICATE-----$/.exec(
        new TextDecoder().decode(bytes).trim(),
      )
    if (!pem) throw new Error('bad')
    try {
      bytes = Uint8Array.from(atob(pem[1]), (c) => c.charCodeAt(0))
    } catch {
      throw new Error('bad')
    }
  }
  function field(start: number, tag: number) {
    if (bytes[start] !== tag || start + 2 > bytes.length) throw new Error('bad')
    let length = bytes[start + 1]
    let content = start + 2
    if (length >= 128) {
      const count = length - 128
      if (count < 1 || count > 2 || content + count > bytes.length) throw new Error('bad')
      length = 0
      for (let i = 0; i < count; i++) length = length * 256 + bytes[content++]
    }
    const end = content + length
    if (!length || end > bytes.length) throw new Error('bad')
    return { content, end }
  }
  const certificate = field(0, 0x30)
  const tbs = field(certificate.content, 0x30)
  const algorithm = field(tbs.end, 0x30)
  const signature = field(algorithm.end, 0x03)
  if (signature.end !== certificate.end || certificate.end !== bytes.length) throw new Error('bad')
}
