import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createGzip } from 'node:zlib'
import { LIMIT, WIRE, encode, receiver } from '../pack.mjs'

test('R13 reject oversized declared and chunked packets before decoding and release shared capacity', async () => {
  const packet = await encode({ ok: true }), size = packet.length, receive = receiver(size + 16)
  let touched = false
  async function *source() { touched = true; yield packet }
  await assert.rejects(receive(source(), undefined, undefined, WIRE + 1), { code: 'pack' })
  assert.equal(touched, false)
  await assert.rejects(receive([packet, packet], size, 16), { code: 'pack', message: /quá lớn/ })
  const held = Promise.withResolvers(), release = Promise.withResolvers()
  async function *slow() { yield packet; held.resolve(); await release.promise }
  const first = receive(slow(), size, 16)
  await held.promise
  await assert.rejects(receive([packet], size, 16), { code: 'busy' })
  release.resolve()
  assert.deepEqual(await first, { ok: true })
  await assert.rejects(receive([packet], size, 5), { code: 'pack' })
  assert.deepEqual(await receive([packet], size, 16), { ok: true })
})

test('R13 an exact 256 MiB JSON packet passes the default wire and decoded limits', async () => {
  const gzip = createGzip({ level: 1 }), block = Buffer.alloc(1 << 20, 32)
  const received = receiver()(gzip)
  for (let i = 0; i < 255; i++) gzip.write(block)
  gzip.write(block.subarray(2))
  gzip.end('{}')
  assert.equal(LIMIT, 256 * block.length)
  assert.deepEqual(await received, {})
})
