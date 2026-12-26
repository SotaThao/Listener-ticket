// The Agent of a ticket works on another machine; everything else of the job stays here. `runAgent` of tg-triage and this
// take the same options and end the same way, so DEV, the journal and the checks do not know the difference.
import { splitModel } from '../bots/tg-triage.mjs'

let last = 0
/** `gate`: the process that started this one and talks to the machine: { send(message), on('message' | 'disconnect', …), off }. */
export const handsOf = gate => options => new Promise((resolve, reject) => {
  if (splitModel(options.model).provider !== 'codex') return reject(Object.assign(new Error('machine_model'), { reason: 'Máy trạm hiện chỉ chạy model của Codex. Chọn model khác hoặc làm trên máy chủ.' }))
  const id = `${process.pid}-${++last}`, { cai_dat = null, chuan_bi = [], tep } = options.project ?? {}
  const done = () => { gate.off('message', hear); gate.off('disconnect', lost); options.signal?.removeEventListener('abort', stop) }
  const hear = message => {
    if (message?.id !== id) return
    if (message.su_kien) for (const event of message.su_kien) options.onProgress?.(event)
    if (message.loi) { done(); reject(Object.assign(new Error(message.loi.message), message.loi)) }
    else if (message.ket_qua) { done(); resolve(message.ket_qua) }
  }
  const lost = () => { done(); reject(new Error('gate_lost')) }
  const stop = () => { gate.send({ huy: id }); done(); reject(new Error('cancelled')) }
  gate.on('message', hear)
  gate.on('disconnect', lost)
  if (options.signal?.aborted) return stop()
  options.signal?.addEventListener('abort', stop, { once: true })
  gate.send({ viec: { id, dir: options.ticketDir, model: options.model, effort: options.effort, prompt: options.prompt, cai_dat, chuan_bi, bo_qua: tep?.bo_qua.source ?? '^(?!)' } })
})
