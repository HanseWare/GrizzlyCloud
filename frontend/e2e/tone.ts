export function tone(hz = 330) {
  const rate = 24000
  const samples = rate * 6
  const pcm = Buffer.alloc(44 + samples * 2)
  pcm.write('RIFF', 0)
  pcm.writeUInt32LE(pcm.length - 8, 4)
  pcm.write('WAVEfmt ', 8)
  pcm.writeUInt32LE(16, 16)
  pcm.writeUInt16LE(1, 20)
  pcm.writeUInt16LE(1, 22)
  pcm.writeUInt32LE(rate, 24)
  pcm.writeUInt32LE(rate * 2, 28)
  pcm.writeUInt16LE(2, 32)
  pcm.writeUInt16LE(16, 34)
  pcm.write('data', 36)
  pcm.writeUInt32LE(samples * 2, 40)
  for (let i = 0; i < samples; i++)
    pcm.writeInt16LE(Math.round(600 * Math.sin((2 * Math.PI * hz * i) / rate)), 44 + i * 2)
  return pcm
}
