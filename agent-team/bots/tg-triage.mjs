// The only door to the code of tg-triage, which is used as it is and never changed here (MM-108). Some of its files carry
// the name of the first project it served; what comes through here works for every project, or is told which one.
import { readFileSync } from 'node:fs'
import { Refused } from '../../listener/gd2-native/microbig-workspace.mjs'

export { splitModel } from '../../listener/gd2-native/codex-agent.mjs'
export { createProgressTracker, recordUsage } from '../../listener/gd2-native/gd2-runner.mjs'
export { readPlan } from '../../listener/gd2-native/microbig-gd2.mjs'
export { pngSize, readResult, sandboxed } from '../../listener/gd2-native/microbig-gd3.mjs'
export { commitBaseline, exportTree, Refused, syncMirror, treeOf, writeFiles } from '../../listener/gd2-native/microbig-workspace.mjs'
export { uploadEvidenceImages } from '../../listener/gd2-native/publish.mjs'
export { stageModels } from '../../listener/gd2-native/stage-settings.mjs'
export { holdsSecret, runAgent } from '../../listener/gd2-native/vendor-agent.mjs'

/** What the sandbox script has to know: the folders of this system, never those of tg-triage. */
export const sandboxEnv = ({ cfg }) => ({ MICROBIG_DATA: cfg.data, GD2_TICKETS_ROOT: cfg.tickets, GD2_CODEX_BIN: cfg.sandbox })

/** The GitHub key of one project, from a file like the one tg-triage keeps. Read for every use, so a withdrawn key stops working. */
export function tokenOf(file, { ma_repo, repo }) {
  const item = JSON.parse(readFileSync(file, 'utf8')).projects.find(project => project.id === ma_repo)
  if (item?.mode !== 'live' || item.repo !== repo || !item.token) throw new Refused('route', repo)
  return item.token
}
