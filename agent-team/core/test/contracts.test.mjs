import assert from 'node:assert/strict'
import { test } from 'node:test'
import { CONTRACTS } from '../contracts.mjs'
import { next, STATES } from '../flow.mjs'
import { openTeam } from '../team.mjs'

const from = {
  askCustomer: 'dang-lam-ro', reply: 'cho-khach', bug: 'dang-lam-ro', work: 'dang-lam-ro', reproduced: 'dang-tai-hien', missing: 'dang-tai-hien',
  toBA: 'dang-de-xuat', toQA: 'dang-de-xuat', proposal: 'dang-de-xuat', assign: 'san-sang', reassign: 'dang-chuyen', fix: 'dang-lam', accepted: 'dang-kiem',
  rejected: 'dang-kiem', checks: 'dang-giao', ci: 'cho-merge', merged: 'cho-merge', live: 'da-trien-khai', liveFailed: 'da-trien-khai',
}
const fields = {
  du_an: 'demo', so: 1, tieu_de: 'Ảnh', nguon: 'tg:1/2',
  noi_dung: 'Trang bìa', tieu_chi: ['Ảnh giữ tỷ lệ'], uu_tien: 2, do_kho: 'de', cach_tai_hien: 'Mở trang bìa', ly_do: 'Ảnh méo', cau_hoi: 'Ảnh nào?',
  nguyen_nhan: 'Sai tỷ lệ', cach_sua: 'Giữ tỷ lệ', tep: ['src/a.tsx'], may: 'A', model: 'm', ban_sua: 'bản 1',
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
