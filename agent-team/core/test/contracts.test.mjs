import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CONTRACTS, validateResult } from '../contracts.mjs'
import { next, STATES } from '../flow.mjs'
import { openTeam } from '../team.mjs'

const from = {
  askCustomer: 'dang-lam-ro', reply: 'cho-khach', bug: 'dang-lam-ro', work: 'dang-lam-ro', reproduced: 'dang-tai-hien', missing: 'dang-tai-hien',
  toBA: 'dang-de-xuat', toQA: 'dang-de-xuat', proposal: 'dang-de-xuat', assign: 'san-sang', reassign: 'dang-chuyen', fix: 'dang-lam', accepted: 'dang-kiem',
  rejected: 'dang-kiem', missingProof: 'dang-giao', checks: 'dang-giao', ci: 'cho-merge', merged: 'cho-merge', live: 'da-trien-khai', liveFailed: 'da-trien-khai',
}
const fields = {
  du_an: 'demo', so: 1, tieu_de: 'Ảnh', nguon: 'tg:1/2',
  tom_tat: 'Giữ tỷ lệ ảnh', hien_tuong: 'Ảnh méo', mong_doi: 'Ảnh đúng tỷ lệ', pham_vi: 'Trang bìa',
  main: 'a'.repeat(40), thay_doi: 'Bỏ chiều cao cố định', cac_buoc: ['Mở ảnh'], cach_thu: ['Thu hẹp trang'],
  anh: 'ban-1-check.png', sha256: 'b'.repeat(64),
  noi_dung: 'Trang bìa', tieu_chi: ['Ảnh giữ tỷ lệ'], uu_tien: 2, do_kho: 'de', cach_tai_hien: 'Mở trang bìa', ly_do: 'Ảnh méo', cau_hoi: 'Ảnh nào?',
  nguyen_nhan: 'Sai tỷ lệ', cach_sua: 'Giữ tỷ lệ', tep: ['src/a.tsx'], may: 'A', model: 'm', ban_sua: 'ban-1',
  bang_chung: 'Ảnh chụp', commit: 'abc', boi: 'owner',
  ke_hoach: { checks: ['TC-1: Xem ảnh'] }, checks: ['TC-1: Không méo'], criteria: [{ id: 'TC-1', ok: true, seen: 'Ảnh không méo' }],
}

test('every contract routes to its recipient and names each missing or mistyped field', t => {
  const team = openTeam(':memory:')
  t.after(team.close)
  const receives = { 'cho-khach': 'listener', 'hoan-thanh': 'listener', 'cho-duyet': 'owner', 'cho-owner': 'owner' }
  for (const [name, contract] of Object.entries(CONTRACTS)) {
    const { by, to, event, need, start, trust, verify } = contract
    assert.ok(start && trust && verify, name)
    const ticket = { trang_thai: from[name], vong_sua: 0, chuyen: 0, tieu_chi: fields.tieu_chi }
    const data = Object.fromEntries(Object.keys(need).map(key => key.split('.')[0]).map(key => [key, fields[key]]))
    if (name === 'rejected') data.criteria = [{ id: 'TC-1', ok: false, seen: 'Ảnh méo' }]
    const send = (payload, role = by) => name === 'intake' ? team.create(role, payload).trang_thai
      : next(ticket, role, event, payload, [{ su_kien: 'ro-loi', vai: 'ba' }]).change.trang_thai
    const state = send(data)
    assert.equal(receives[state] || STATES[state].lam, to, name)
    for (const luu_y of [[], ['Xem thêm trên điện thoại']]) assert.equal(send({ ...data, luu_y }), state)
    for (const luu_y of [null, 'ghi chú', [''], ['   '], [1]]) assert.throws(() => send({ ...data, luu_y }), /luu_y/, name)
    const key = 'ghp_' + 'a1B2'.repeat(9)
    assert.throws(() => send({ ...data, luu_y: ['An toàn', 'Khóa ' + key] }),
      error => error.code === 'secret' && error.message.includes('luu_y') && !error.message.includes(key), name)
    assert.throws(() => send(data, name === 'intake' ? 'qa' : 'owner'), { code: 'role' })
    for (const [key, spec] of Object.entries(need)) {
      assert.ok(spec.type, key)
      for (const value of [undefined, {}]) {
        const invalid = structuredClone(data), path = key.split('.'), leaf = path.pop()
        const parent = path.reduce((obj, part) => obj[part], invalid)
        if (value === undefined) delete parent[leaf]
        else parent[leaf] = value
        assert.throws(() => send(invalid), e => e.code === 'data' && e.message.includes(key), name + '.' + key)
      }
    }
  }
})

test('proposal, fix and both QA decisions must cover the actual criterion IDs', () => {
  for (const name of ['proposal', 'fix', 'accepted', 'rejected', 'live', 'liveFailed']) {
    const { by, event } = CONTRACTS[name]
    const ticket = { trang_thai: from[name], tieu_chi: ['Ảnh đúng tỷ lệ', 'Có mô tả'], vong_sua: 0 }
    const send = ids => {
      const checks = ids.map(id => id + ': Xem TC-2')
      const criteria = ids.map(id => ({ id, ok: !['rejected', 'liveFailed'].includes(name), seen: 'Xem TC-2' }))
      return next(ticket, by, event, { ...fields, checks, ke_hoach: { checks }, criteria })
    }
    assert.throws(() => send(['TC-1']), /TC-2/, name)
    assert.throws(() => send(['TC-1', 'TC-1']), /TC-2/, name)
    for (const bad of ['TC-3', 'TC-01', 'TC-0', 'tc-1', '']) assert.throws(() => send(['TC-1', 'TC-2', bad]), { code: 'data' })
    assert.doesNotThrow(() => send(['TC-2', 'TC-1']), name)
    if (by === 'qa') assert.throws(() => send(['TC-1', 'TC-2', 'TC-1']), { code: 'data' })
  }
  const ticket = { trang_thai: 'dang-kiem', tieu_chi: fields.tieu_chi }
  for (const item of [{ ok: false }, { ok: 'true' }, { seen: ' ' }]) {
    assert.throws(() => next(ticket, 'qa', 'nghiem-thu-dat', { ...fields, criteria: [{ ...fields.criteria[0], ...item }] }), /criteria/)
  }
  for (const checks of [[''], ['Mở TC-1'], ['TC-1:  '], ['TC-1']]) {
    assert.throws(() => next({ ...ticket, trang_thai: 'dang-lam' }, 'dev', 'tra-ban-sua', { ...fields, checks }), /checks/)
  }
})

test('the BA contract refuses an empty criterion or more than six instead of renumbering by truncation', () => {
  for (const tieu_chi of [[], ['OK', '  '], Array(7).fill('OK')]) {
    assert.throws(() => next({ trang_thai: 'dang-lam-ro' }, 'ba', 'ro-viec', { ...fields, tieu_chi }), /tieu_chi/)
  }
})

test('BA separates the request, observed and expected results or the scope of new work', () => {
  const send = (event, data) => next({ trang_thai: 'dang-lam-ro' }, 'ba', event, data)
  for (const [event, key] of [['ro-loi', 'hien_tuong'], ['ro-loi', 'mong_doi'], ['ro-viec', 'pham_vi'], ['ro-loi', 'tom_tat'], ['ro-viec', 'tom_tat']]) {
    assert.throws(() => send(event, { ...fields, [key]: ' ' }), new RegExp(key))
  }
})

test('fixed needs a change and nonempty steps even with valid checks', () => {
  const good = { status: 'fixed', checks: fields.checks, change: 'Đổi tỷ lệ', steps: ['Mở ảnh'] }
  for (const [key, value] of [['change', ' '], ['steps', []], ['steps', ['Mở', ' ']], ['steps', 'Mở']]) {
    assert.throws(() => validateResult({ ...good, [key]: value }, fields), new RegExp(key))
  }
})

test('an incomplete failure cannot spend the shared repair, even when all observations say pass', () => {
  const send = data => next({ trang_thai: 'dang-kiem', tieu_chi: fields.tieu_chi, vong_sua: 0 }, 'qa', 'khong-dat', data)
  const failed = { ...fields, criteria: [{ id: 'TC-1', ok: false, seen: 'Ảnh méo' }] }
  for (const cach_thu of [undefined, ' ', [], [' ']]) assert.throws(() => send({ ...failed, cach_thu }), /cach_thu/)
  assert.throws(() => send(fields), /criteria/)
  assert.throws(() => send({ ...failed, criteria: [{ id: 'TC-1', ok: false, seen: '' }] }), /criteria\.TC-1\.seen/)
  assert.equal(send(failed).change.vong_sua, 1)
})

test('a vague question or an echo does not consume either peer return', t => {
  const team = openTeam(':memory:')
  t.after(team.close)
  const { id } = team.create('listener', fields)
  team.event('ba', id, 'ro-loi', fields, team.claim('ba', 'ba').key)
  team.event('qa', id, 'tai-hien-duoc', fields, team.claim('qa', 'qa').key)
  for (const event of ['tra-ba', 'tra-qa']) {
    const { key } = team.claim('dev', 'dev'), count = team.history(id).length
    for (const cau_hoi of ['Chưa rõ', ' CHƯA RÕ?! ', 'Không rõ.', 'Ảnh méo?', 'Ảnh nào?\nChưa rõ']) {
      assert.throws(() => team.event('dev', id, event, { ly_do: 'Ảnh méo', cau_hoi }, key), /cau_hoi/)
    }
    assert.equal(team.history(id).length, count)
    assert.equal(team.event('dev', id, event, { ly_do: 'Ảnh méo', cau_hoi: 'Ảnh nào?' }, key).trang_thai, event === 'tra-ba' ? 'dang-lam-ro' : 'dang-tai-hien')
    if (event === 'tra-ba') team.event('ba', id, 'ro-loi', fields, team.claim('ba', 'ba').key)
    team.event('qa', id, 'tai-hien-duoc', fields, team.claim('qa', 'qa').key)
  }
})

test('a blank Owner answer in the old history cannot replenish a peer return', () => {
  const ticket = { trang_thai: 'dang-de-xuat' }
  const history = [{ vai: 'dev', su_kien: 'tra-ba' }, { vai: 'dev', su_kien: 'hoi-owner', du_lieu: { tra: 'tra-ba' } },
    { vai: 'owner', su_kien: 'tra-loi', du_lieu: { den: 'dang-de-xuat', noi_dung: '  ' } }]
  assert.equal(next(ticket, 'dev', 'tra-ba', fields, history).change.trang_thai, 'cho-owner')
})

test('the queue itself refuses a blank answer to a repeated peer return', () => {
  const ticket = { trang_thai: 'cho-owner', tieu_chi: fields.tieu_chi }, history = [{ vai: 'dev', su_kien: 'hoi-owner', du_lieu: { tra: 'tra-ba' } }]
  const answer = (noi_dung, past = history) => next(ticket, 'owner', 'tra-loi', { den: 'dang-de-xuat', noi_dung }, past).change.trang_thai
  assert.throws(() => answer('  '), /Cần trả lời/)
  assert.equal(answer('Khung 390 px'), 'dang-de-xuat')
  assert.equal(answer(undefined, [{ vai: 'dev', su_kien: 'hoi-owner', du_lieu: {} }]), 'dang-de-xuat')
})

test('acceptance belongs to this fix and names the matching picture with its digest', () => {
  const ticket = { trang_thai: 'dang-kiem', tieu_chi: fields.tieu_chi, ban_sua: fields.ban_sua }
  for (const [key, value] of [['ban_sua', 'ban-2'], ['anh', 'ban-2-check.png'], ['anh', '../ban-1-check.png'], ['sha256', 'abc']]) {
    assert.throws(() => next(ticket, 'qa', 'nghiem-thu-dat', { ...fields, [key]: value }), new RegExp(key))
  }
  assert.equal(next({ ...ticket, trang_thai: 'dang-giao' }, 'giao', 'thieu-bang-chung', { ly_do: 'Ảnh không khớp' }).change.trang_thai, 'dang-kiem')
})
