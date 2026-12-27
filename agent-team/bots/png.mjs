// Whether a file really is a picture somebody can look at.
import { crc32, inflateSync } from 'node:zlib'

/** A digest can match even when the file contains nothing but a plausible PNG header. */
export function readablePng(data) {
  if (!data || data.length < 1000 || data.toString('latin1', 0, 8) !== '\x89PNG\r\n\x1a\n') return false
  const width = data.readUInt32BE(16), height = data.readUInt32BE(20), depth = data[24], color = data[25]
  const depths = { 0: [1, 2, 4, 8, 16], 2: [8, 16], 3: [1, 2, 4, 8], 4: [8, 16], 6: [8, 16] }
  if (width < 200 || height < 200 || !depths[color]?.includes(depth) || data[26] || data[27] || data[28] > 1) return false
  const parts = []
  let palette = false, previous = ''
  for (let at = 8; at + 12 <= data.length;) {
    const size = data.readUInt32BE(at), type = data.toString('latin1', at + 4, at + 8), end = at + 8 + size
    if (end + 4 > data.length || crc32(data.subarray(at + 4, end)) !== data.readUInt32BE(end)) return false
    if (at === 8) {
      if (type !== 'IHDR' || size !== 13) return false
    } else if (type === 'PLTE') {
      if (palette || parts.length || color === 0 || color === 4 || !size || size % 3 || size > 768 || (color === 3 && size > 3 * 2 ** depth)) return false
      palette = true
    } else if (type === 'IDAT') {
      if ((parts.length && previous !== 'IDAT') || (color === 3 && !palette)) return false
      parts.push(data.subarray(at + 8, end))
    } else if (type === 'IEND') {
      if (size || end + 4 !== data.length || !parts.length) return false
    } else if (!/^[a-z][a-zA-Z][A-Z][a-zA-Z]$/.test(type)) return false // unknown critical chunk
    previous = type
    at = end + 4
  }
  if (previous !== 'IEND') return false
  // Adam7 images have seven passes. Each row of each pass starts with a filter byte.
  const bits = depth * [1, 0, 3, 1, 2, 0, 4][color]
  const passes = data[28] ? [[0, 0, 8, 8], [4, 0, 8, 8], [0, 4, 4, 8], [2, 0, 4, 4], [0, 2, 2, 4], [1, 0, 2, 2], [0, 1, 1, 2]] : [[0, 0, 1, 1]]
  const rows = passes.map(([x, y, dx, dy]) => [1 + Math.ceil(Math.ceil((width - x) / dx) * bits / 8), Math.ceil((height - y) / dy)])
  const expected = rows.reduce((total, [stride, count]) => total + stride * count, 0)
  if (expected > 128 << 20) return false // bound expansion even if the header itself is corrupt
  const compressed = Buffer.concat(parts)
  try {
    const { buffer, engine } = inflateSync(compressed, { info: true, maxOutputLength: expected })
    if (engine.bytesWritten !== compressed.length || buffer.length !== expected) return false
    let offset = 0
    for (const [stride, count] of rows) for (let i = 0; i < count; i++, offset += stride) if (buffer[offset] > 4) return false
    return true
  } catch { return false }
}
