// The Agent of a ticket works on another machine; everything else of the job stays here. `runAgent` of tg-triage and this
// take the same options and end the same way, so DEV, the journal and the checks do not know the difference.
import { randomBytes } from 'node:crypto'
import { agentOf } from './accounts.mjs'

/** `gate`: the process that started this one and talks to the machine: { send(message), on('message' | 'disconnect', …), off }. */
export const handsOf = gate => options => new Promise((resolve, reject) => {
  if (!agentOf(options.model)) return reject(Object.assign(new Error('machine_model'), { reason: `Máy trạm không chạy được model ${options.model} qua Orca. Chọn model khác.` }))
  const id = randomBytes(12).toString('hex'), { ma, cai_dat = null, chuan_bi = [], tep } = options.project ?? {}
  const done = () => { gate.off('message', hear); gate.off('disconnect', lost); options.signal?.removeEventListener('abort', stop) }
  const hear = message => {
    if (message?.id !== id) return
    if (message.su_kien) for (const event of message.su_kien) options.onProgress?.(event)
    if (message.loi) { done(); reject(Object.assign(new Error(message.loi.message), message.loi)) }
    else if (message.ket_qua) { done(); resolve(message.ket_qua) }
  }
  const lost = () => { done(); reject(new Error('gate_lost')) }
  const stop = () => { done(); reject(new Error('cancelled')); if (gate.connected !== false) gate.send({ huy: id }) }
  gate.on('message', hear)
  gate.on('disconnect', lost)
  if (options.signal?.aborted) return stop()
  options.signal?.addEventListener('abort', stop, { once: true })
  gate.send({ viec: { id, ten: ma && options.so ? `${ma}-${options.so}` : undefined, dir: options.ticketDir, model: options.model, effort: options.effort, prompt: options.prompt, cai_dat, chuan_bi, bo_qua: tep?.bo_qua.source ?? '^(?!)', chay: options.executables } })
})
