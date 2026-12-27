// The process of the gate:  node run.mjs <settings.json> cong-may
import { fork } from 'node:child_process'
import { existsSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { stageModels } from '../bots/tg-triage.mjs'
import { desk as makeDesk, gateAddress, gateServer, tend } from './gate.mjs'
import { openMachines } from './registry.mjs'
import { trySample } from './sample.mjs'

const RUN = fileURLToPath(new URL('../bots/run.mjs', import.meta.url))

/** One DEV for each machine that may work, a process of its own. Its Agent works on the machine, see hands.mjs. */
export function childrenOf({ settings, desk, start = ten => fork(RUN, [settings, 'dev', ten, '--xa'], { stdio: ['ignore', 'inherit', 'inherit', 'ipc'] }), pause = 10000, log = console.error }) {
  const running = new Map(), rest = new Map()
  return {
    has: ten => running.has(ten),
    start(ten) {
      if (running.has(ten) || Date.now() < (rest.get(ten) ?? 0)) return
      const owner = desk.registration(ten), child = start(ten)
      running.set(ten, child)
      const tell = message => { if (running.get(ten) === child && child.connected) child.send(message) }
      child.on('message', ({ viec, huy }) => {
        if (running.get(ten) !== child) return // what it still said while it was being stopped
        if (viec) desk.give(ten, viec, {
          events: su_kien => tell({ id: viec.id, su_kien }),
          // The DEV that cancelled already knows. A refusal here would turn into a question to the Owner.
          answer: answer => { if (!answer.huy) tell({ id: viec.id, ...answer }) },
        }, owner)
        if (huy) desk.drop(ten, huy)
      })
      const end = why => { if (running.get(ten) !== child) return; running.delete(ten); rest.set(ten, Date.now() + pause); desk.drop(ten); log(`[cong-may] DEV của ${ten} dừng: ${why}`) }
      child.on('error', error => end(error.message))
      child.on('exit', code => end('mã ' + code))
    },
    stop(ten) { const child = running.get(ten); if (!child) return; running.delete(ten); desk.drop(ten); child.kill() },
    stopAll() { for (const ten of [...running.keys()]) this.stop(ten) },
  }
}

export async function runGate({ settings, given, team, every = 2000, log = console.error }) {
  const address = gateAddress(given.cong_may), machines = openMachines(join(given.home, 'machines.sqlite')), desk = makeDesk({ machines, log }), children = childrenOf({ settings, desk, log }), waits = new Map()
  if (existsSync(join(given.home, 'may-tram'))) rmSync(join(given.home, 'may-tram'), { recursive: true, force: true }) // samples of an earlier process
  const trying = new Map()
  const cancelSample = ten => { trying.get(ten)?.abort(); trying.delete(ten) }
  const sample = ten => {
    if (trying.has(ten)) return
    const { model, effort } = stageModels(given.models, 'execution').primary
    const stop = new AbortController()
    trying.set(ten, stop)
    trySample({ home: given.home, desk, ten, model, effort, signal: stop.signal })
      .then(result => { if (!stop.signal.aborted && !result.huy) machines.tested(ten, result) })
      .catch(error => log(`[cong-may] ${ten}: ${error.message}`))
      .finally(() => { if (trying.get(ten) === stop) trying.delete(ten) })
  }
  const server = gateServer({ machines, desk, log })
  await new Promise((done, fail) => { server.once('error', fail); server.listen(address.port, address.host, done) })
  const round = () => { try { machines.gateAt(address.url); tend({ team, machines, desk, children, sample, cancelSample, waits }) } catch (error) { log(`[cong-may] ${error.message}`) } }
  round()
  const timer = setInterval(round, every)
  return { address, server, machines, desk, close() {
    clearInterval(timer)
    children.stopAll()
    for (const ten of trying.keys()) { cancelSample(ten); desk.drop(ten) }
    server.closeAllConnections()
    server.close()
    machines.close()
  } }
}
