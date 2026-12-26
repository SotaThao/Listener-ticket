// What the button "i" shows (section 5.9 of the business document). It belongs to this version of the program (MM-90).
// `ma`: the checks of checks.mjs that tell whether the step is done. `lenh`: to copy; `cho`: what the command is for.
const PLAYWRIGHT = '1.66.0', CODEX = '0.169.1'
const node = {
  windows: 'winget install --id OpenJS.NodeJS.LTS -e; winget install --id Git.Git -e',
  linux: 'curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash - && sudo apt-get install -y nodejs git',
  macos: 'brew install node git',
}
const home = { windows: '$HOME\\.agent-team', linux: '~/.agent-team', macos: '~/.agent-team' }
const sleep = {
  windows: ['Mở PowerShell bằng quyền quản trị rồi chạy:', 'powercfg /change standby-timeout-ac 0; powercfg /change hibernate-timeout-ac 0'],
  linux: ['Chạy bằng tài khoản có quyền sudo:', 'sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target'],
  macos: ['Chạy trong Terminal bằng tài khoản quản trị:', 'sudo pmset -a sleep 0 disksleep 0'],
}
const user = {
  windows: ['Mở PowerShell bằng quyền quản trị. Máy sẽ hỏi mật khẩu mới. Sau đó đăng nhập Windows bằng tài khoản này:', "New-LocalUser -Name 'agent' -Password (Read-Host -AsSecureString 'Mat khau moi'); Add-LocalGroupMember -SID 'S-1-5-32-545' -Member 'agent'"],
  linux: ['Tạo tài khoản, không thêm vào nhóm sudo. Lệnh thứ hai cho chương trình chạy khi chưa ai đăng nhập:', 'sudo adduser agent && sudo loginctl enable-linger agent'],
  macos: ['Vào Cài đặt hệ thống, Người dùng & Nhóm, thêm người dùng loại "Tiêu chuẩn" tên agent. Đăng nhập màn hình bằng tài khoản đó.'],
}
const network = {
  windows: 'winget install --id Tailscale.Tailscale -e; tailscale up',
  linux: 'curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up',
  macos: 'brew install --cask tailscale',
}
const orca = {
  windows: 'Cài Orca, đăng nhập cùng tài khoản Orca của bạn. Orca trên Windows không có chế độ tự giám sát, nên phải mở sẵn Orca.',
  linux: 'Cài Orca, đăng nhập cùng tài khoản Orca của bạn. Lệnh của Orca trên Linux tên là orca-ide.',
  macos: 'Cài Orca, đăng nhập cùng tài khoản Orca của bạn. Tài khoản agent phải đang đăng nhập màn hình.',
}
function browser(he) {
  const at = home[he], cli = he === 'windows' ? `${at}\\tools\\node_modules\\playwright\\cli.js` : `${at}/tools/node_modules/playwright/cli.js`
  const tools = `npm install --prefix "${he === 'windows' ? at : '$HOME/.agent-team'}${he === 'windows' ? '\\' : '/'}tools" --save-exact --no-audit --no-fund playwright@${PLAYWRIGHT} @openai/codex@${CODEX}`
  return [tools, he === 'windows' ? `$env:PLAYWRIGHT_BROWSERS_PATH="${at}\\browsers"; node "${cli}" install chromium` : `PLAYWRIGHT_BROWSERS_PATH=${at}/browsers node ${cli} install chromium`]
}
const login = { windows: `& "${home.windows}\\tools\\node_modules\\.bin\\codex.cmd" login`, linux: '~/.agent-team/tools/node_modules/.bin/codex login --device-auth', macos: '~/.agent-team/tools/node_modules/.bin/codex login' }

export function guide(he) {
  const [tools, chromium] = browser(he)
  return [
    { so: 1, ten: 'Chuẩn bị máy', ma: ['dia', 'ngu'], loi: ['Cần trống ít nhất 10 GB. Máy không được tự ngủ khi cắm điện.', sleep[he][0]], lenh: [{ cho: 'Tắt chế độ ngủ', lenh: sleep[he][1] }] },
    { so: 2, ten: 'Mạng', ma: ['mang'], loi: ['Máy phải vào cùng mạng Tailscale với máy chủ. Đăng nhập Tailscale bằng tài khoản của bạn.'], lenh: [{ cho: 'Cài Tailscale', lenh: network[he] }] },
    { so: 3, ten: 'Tài khoản cho agent', ma: ['tai-khoan'], loi: ['Agent chạy bằng một tài khoản riêng của máy, không có quyền quản trị và không có dữ liệu cá nhân.', user[he][0]], lenh: user[he][1] ? [{ cho: 'Tạo tài khoản', lenh: user[he][1] }] : [] },
    { so: 4, ten: 'Orca', ma: ['orca'], loi: [orca[he], 'Chưa có Orca thì máy vẫn nhận việc được. Bạn chỉ không xem được máy này trong Orca.'], lenh: [] },
    { so: 5, ten: 'Công cụ', ma: ['git', 'trinh-duyet'], loi: ['Cần Node 22 trở lên và Git. Cài hai công cụ này bằng tài khoản quản trị.', 'Hai lệnh sau chạy bằng tài khoản agent.'], lenh: [{ cho: 'Cài Node và Git', lenh: node[he] }, { cho: 'Cài Codex và Playwright', lenh: tools }, { cho: 'Cài trình duyệt chụp ảnh', lenh: chromium }] },
    { so: 6, ten: 'Tài khoản AI', ma: ['ai'], loi: ['Đăng nhập Codex ngay trên máy này, bằng tài khoản agent. Không chép tệp đăng nhập từ máy khác.', 'Máy trạm hiện chỉ chạy model của Codex.'], lenh: [{ cho: 'Đăng nhập Codex', lenh: login[he] }] },
    { so: 7, ten: 'Kết nối', ma: [], loi: ['Bấm "Thêm máy" để lấy lệnh cài. Chạy lệnh đó bằng tài khoản agent' + (he === 'windows' ? ', trong PowerShell.' : ', trong Terminal.'), 'Lệnh dùng được một lần, trong 15 phút, cho một máy.'], lenh: [] },
    { so: 8, ten: 'Xử lý lỗi', ma: [], loi: ['Mục nào chưa đạt thì sửa trên máy đó. Trong lúc chờ duyệt, máy tự kiểm lại mỗi phút và kết quả hiện ngay trên trang này.',
      '"Không tới được cổng máy": Tailscale chưa bật, hoặc cổng máy trên máy chủ chưa chạy.', '"Lệnh cài đã dùng, đã hủy hoặc quá 15 phút": tạo lệnh mới.',
      'Việc mẫu không đạt: đọc lý do ở dòng của máy, sửa, rồi bấm "Kiểm lại".'], lenh: [{ cho: 'Tự kiểm trên máy', lenh: he === 'windows' ? 'node "$HOME\\.agent-team\\app\\agent-team\\machines\\worker.mjs" kiem' : 'node ~/.agent-team/app/agent-team/machines/worker.mjs kiem' }] },
  ]
}
/** For the machine itself: one use, one machine. */
export const installCommand = (he, url, code) => he === 'windows'
  ? `irm ${url}/cai.mjs -OutFile "$env:TEMP\\cai-may.mjs"; node "$env:TEMP\\cai-may.mjs" ${url} ${code}`
  : `curl -fsS ${url}/cai.mjs -o ~/.cai-may.mjs && node ~/.cai-may.mjs ${url} ${code}`
