// Settings split between host settings.json and Owner <home>/cai-dat.json (#140 part A).
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { readOwnerSettings, settingsOf, updateOwnerSettings, writeConnectionToken, writeOwnerSettings } from '../settings.mjs'
import { openTeam } from '../team.mjs'

const OWNER = fileURLToPath(new URL('../owner.mjs', import.meta.url))

function makeWorkspace(t) {
  const root = mkdtempSync(join(tmpdir(), 'team-settings-'))
  const home = join(root, 'home')
  mkdirSync(home, { recursive: true })
  const serverFile = join(root, 'settings.json')
  t.after(() => rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  return { root, home, serverFile }
}

test('settingsOf works unchanged without cai-dat.json and replaces whole Owner sections when present', t => {
  const { home, serverFile } = makeWorkspace(t)
  const hostToken = join(home, 'host.token')
  writeFileSync(hostToken, '123456:hostTokenValue1234567890')
  const server = {
    home,
    models: '/etc/models.json',
    routes: '/etc/routes.json',
    sandbox: '/opt/sandbox.sh',
    quota: { codex: '/tmp/q.json' },
    cong_may: { dia_chi: '127.0.0.1', cong: 8790 },
    ket_noi: { 'tg-cu': { loai: 'telegram-bot', khoa: hostToken } },
    bao_cao: { ket_noi: 'tg-cu', den: '999', gio: 18 },
    nhat_ky: { demo: 'https://git.example/old.git' },
  }
  writeFileSync(serverFile, JSON.stringify(server, null, 2))

  // Without cai-dat.json: legacy behavior is preserved verbatim.
  assert.deepEqual(settingsOf(serverFile), server)

  // Owner writes ket_noi and bao_cao: replaces those sections wholly, keeps host sections intact.
  const ownerToken = writeConnectionToken(home, 'tg-moi', '999888:ownerTokenValue1234567890')
  writeOwnerSettings(home, {
    ket_noi: { 'tg-moi': { loai: 'telegram-bot', khoa: ownerToken, bot_id: 999888, ten_bot: 'my_bot', quyen_doc_nhom: true } },
    bao_cao: null,
  })
  const merged = settingsOf(serverFile)
  assert.deepEqual(Object.keys(merged.ket_noi), ['tg-moi'])
  assert.equal(merged.bao_cao, null)
  assert.equal(merged.sandbox, '/opt/sandbox.sh')
  assert.deepEqual(merged.nhat_ky, server.nhat_ky, 'sections absent from cai-dat.json keep host values')

  if (process.platform !== 'win32') {
    assert.equal(statSync(join(home, 'cai-dat.json')).mode & 0o777, 0o600)
    assert.equal(statSync(ownerToken).mode & 0o777, 0o600)
  }
})

test('cai-dat.json refuses host-only keys, unknown keys, and paths escaping home', t => {
  const { root, home, serverFile } = makeWorkspace(t)
  writeFileSync(serverFile, JSON.stringify({ home, sandbox: '/bin/safe' }))

  for (const bad of [
    { sandbox: '/tmp/evil.sh' },
    { home: root },
    { models: '/tmp/m.json' },
    { routes: '/tmp/r.json' },
    { quota: {} },
    { cong_may: { dia_chi: '127.0.0.1', cong: 9999 } },
    { khoa_la: true },
    { ket_noi: { ok: { loai: 'telegram-bot', khoa: join(root, 'outside.token') } } },
    { ket_noi: { 'Bad Name': { loai: 'telegram-bot', khoa: join(home, 'a.token') } } },
    { bao_cao: { ket_noi: 'tg', gio: 25 } },
  ]) {
    assert.throws(() => writeOwnerSettings(home, bad), { code: 'settings' })
  }
  assert.equal(existsSync(join(home, 'cai-dat.json')), false)

  // The host file under the name of the Owner file: say so, not that "home" is not allowed.
  writeFileSync(join(home, 'cai-dat.json'), JSON.stringify({ home }))
  assert.throws(() => settingsOf(join(home, 'cai-dat.json')), { code: 'settings', message: /đặt tên khác/ })
})

test('corrupt cai-dat.json reports a clear error in Admin and is never overwritten', t => {
  const { home, serverFile } = makeWorkspace(t)
  writeFileSync(serverFile, JSON.stringify({ home }))
  const team = openTeam(join(home, 'team.sqlite'))
  team.close()
  const brokenRaw = '{ "ket_noi": [broken'
  writeFileSync(join(home, 'cai-dat.json'), brokenRaw)

  assert.throws(() => readOwnerSettings(home), { code: 'settings' })
  assert.throws(() => settingsOf(serverFile), { code: 'settings' })
  assert.throws(() => writeOwnerSettings(home, { bao_cao: null }), { code: 'settings' })
  assert.throws(() => updateOwnerSettings(home, d => d), { code: 'settings' })
  assert.equal(readFileSync(join(home, 'cai-dat.json'), 'utf8'), brokenRaw, 'corrupt file must not be overwritten')

  const view = JSON.parse(spawnSync(process.execPath, [OWNER, join(home, 'team.sqlite')], {
    input: JSON.stringify({ op: 'view' }),
    encoding: 'utf8',
  }).stdout)
  assert.equal(view.ok, true)
  assert.match(view.cai_dat.loi, /cai-dat\.json.*hỏng/)
  assert.equal(readFileSync(join(home, 'cai-dat.json'), 'utf8'), brokenRaw)
})
