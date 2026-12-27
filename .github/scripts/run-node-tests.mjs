// Run Node test suites discovered from directories, with optional deterministic sharding
// and a Vietnamese job summary that always lists skipped tests and their reasons.
import { spawnSync } from 'node:child_process'
import { appendFileSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

function parseArgs(argv) {
  const opts = {
    title: process.env.TEST_TITLE || 'Kiểm thử Node',
    dirs: process.env.TEST_DIRS || '',
    shard: process.env.TEST_SHARD || '',
  }
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--title') opts.title = argv[++i] || opts.title
    else if (argv[i] === '--dirs') opts.dirs = argv[++i] || ''
    else if (argv[i] === '--shard') opts.shard = argv[++i] || ''
    else throw new Error(`Unknown argument: ${argv[i]}`)
  }
  return opts
}

function discoverFiles(dirList) {
  const found = []
  for (const dir of dirList) {
    const entries = readdirSync(dir, { withFileTypes: true })
    for (const entry of entries) {
      if (entry.isFile() && entry.name.endsWith('.test.mjs')) {
        found.push(`${dir.replaceAll('\\', '/')}/${entry.name}`)
      }
    }
  }
  return found.sort()
}

function selectShard(files, shardSpec) {
  if (!shardSpec) return files
  const match = /^(\d+)\/(\d+)$/.exec(shardSpec.trim())
  if (!match) throw new Error(`Invalid shard spec: ${shardSpec}`)
  const index = Number(match[1])
  const total = Number(match[2])
  if (index < 1 || total < 1 || index > total) {
    throw new Error(`Shard out of range: ${shardSpec}`)
  }
  return files.filter((_, i) => (i % total) + 1 === index)
}

function parseTap(tapText) {
  const counts = { tests: 0, pass: 0, fail: 0, cancelled: 0, skipped: 0, todo: 0 }
  const skips = []
  for (const rawLine of tapText.split(/\r?\n/)) {
    const stat = /^#\s+(tests|pass|fail|cancelled|skipped|todo)\s+(\d+)\s*$/.exec(rawLine)
    if (stat) {
      counts[stat[1]] = Number(stat[2])
      continue
    }
    // Capture both top-level and indented subtest skip lines from TAP output.
    const skip = /^\s*ok\s+\d+\s+-\s+(.+?)\s+#\s+SKIP(?:\s+(.*))?$/i.exec(rawLine)
    if (skip) {
      skips.push({
        name: skip[1].trim(),
        reason: (skip[2] || '').trim() || 'không ghi lý do (skip: true)',
      })
    }
  }
  return { counts, skips }
}

function writeSummary(title, files, parsed, exitCode) {
  const { counts, skips } = parsed
  const lines = [
    `## ${title}`,
    '',
    `- **Trạng thái:** ${exitCode === 0 ? 'Đạt' : `Thất bại (mã thoát ${exitCode})`}`,
    `- **Số tệp đã chạy:** ${files.length}`,
    '',
    '| Tổng | Đạt | Trượt | Hủy | Bỏ qua | Todo |',
    '|---:|---:|---:|---:|---:|---:|',
    `| ${counts.tests} | ${counts.pass} | ${counts.fail} | ${counts.cancelled} | ${counts.skipped} | ${counts.todo} |`,
    '',
    '### Danh sách tệp đã chạy',
    ...files.map(file => `- \`${file}\``),
  ]
  if (skips.length > 0 || counts.skipped > 0) {
    lines.push('', '### Các bài kiểm thử bị bỏ qua (không tính vào Đạt)')
    if (skips.length > 0) {
      for (const item of skips) {
        lines.push(`- \`${item.name}\` — lý do: ${item.reason}`)
      }
    } else {
      lines.push(`- Có ${counts.skipped} bài bị bỏ qua (xem log chi tiết ở trên).`)
    }
  }
  lines.push('')
  const markdown = lines.join('\n')
  if (process.env.GITHUB_STEP_SUMMARY) {
    appendFileSync(process.env.GITHUB_STEP_SUMMARY, markdown, 'utf8')
  }
  if (skips.length > 0) {
    console.log('\nCác bài kiểm thử bị bỏ qua (không tính vào Đạt):')
    for (const item of skips) {
      console.log(`  - ${item.name}: ${item.reason}`)
    }
  }
}

const opts = parseArgs(process.argv.slice(2))
const dirs = opts.dirs.split(',').map(s => s.trim()).filter(Boolean)
if (dirs.length === 0) {
  console.error('Thiếu danh sách thư mục kiểm thử (TEST_DIRS hoặc --dirs).')
  process.exit(2)
}

const allFiles = discoverFiles(dirs)
if (allFiles.length === 0) {
  console.error(`Không tìm thấy tệp *.test.mjs nào trong: ${dirs.join(', ')}`)
  process.exit(2)
}

const files = selectShard(allFiles, opts.shard)
if (files.length === 0) {
  console.log(`Phần ${opts.shard} chưa có tệp nào (tổng ${allFiles.length} tệp).`)
  process.exit(0)
}

console.log(`Chạy ${files.length}/${allFiles.length} tệp kiểm thử Node:`)
for (const file of files) console.log(`  - ${file}`)

const tempDir = mkdtempSync(join(tmpdir(), 'node-test-ci-'))
const tapFile = join(tempDir, 'result.tap')
let exitCode = 1
try {
  const run = spawnSync(
    process.execPath,
    [
      '--test',
      '--test-reporter=spec',
      '--test-reporter-destination=stdout',
      '--test-reporter=tap',
      `--test-reporter-destination=${tapFile}`,
      ...files,
    ],
    { stdio: 'inherit' },
  )
  exitCode = run.status ?? 1
  let tapText = ''
  try {
    tapText = readFileSync(tapFile, 'utf8')
  } catch {
    // TAP file may be empty if Node terminated abnormally before writing output.
  }
  const parsed = parseTap(tapText)
  writeSummary(opts.title, files, parsed, exitCode)
} finally {
  rmSync(tempDir, { recursive: true, force: true })
}

process.exit(exitCode)
