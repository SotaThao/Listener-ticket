// What the button "i" shows (section 5.9 of the business document). It belongs to this version of the program (MM-90).
// `ma`: the checks of checks.mjs that tell whether the step is done. `lenh`: to copy; `cho`: what the command is for.
const PLAYWRIGHT = '1.66.0', CODEX = '0.169.1', CLAUDE = 'latest'
const node = {
  windows: 'winget install --id OpenJS.NodeJS.LTS -e; winget install --id Git.Git -e',
  linux: 'curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash - && sudo apt-get install -y nodejs git',
  macos: 'brew install node git',
}
const homebrew = [
  { cho: 'Cài Homebrew (nếu máy chưa có brew)', lenh: '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"' },
  { cho: 'Nạp brew và node vào PATH của zsh (chạy trên cả tài khoản quản trị và agent)', lenh: '[ -x /opt/homebrew/bin/brew ] && B=/opt/homebrew/bin/brew || B=/usr/local/bin/brew; [ -x "$B" ] && eval "$($B shellenv)" && (grep -Fq "$B shellenv" ~/.zprofile 2>/dev/null || printf \'eval "$(%s shellenv)"\\n\' "$B" >> ~/.zprofile)' },
]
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
  windows: ['Cài Orca bằng tài khoản agent và mở sẵn. Đặt Orca tự mở khi đăng nhập Windows: Windows không chạy Orca khi chưa ai đăng nhập.', []],
  linux: ['Cài Orca bằng tài khoản agent. Lệnh của Orca trên Linux tên là orca-ide. Máy không có màn hình thì chạy Orca bằng lệnh dưới, và để lệnh đó chạy mãi.', [{ cho: 'Chạy Orca khi máy không có màn hình', lenh: 'orca-ide serve' }]],
  macos: ['Cài Orca bằng tài khoản agent và mở sẵn. Tài khoản agent phải đang đăng nhập màn hình.', []],
}
function browser(he) {
  const at = home[he], cli = he === 'windows' ? `${at}\\tools\\node_modules\\playwright\\cli.js` : `${at}/tools/node_modules/playwright/cli.js`
  const tools = `npm install --prefix "${he === 'windows' ? at : '$HOME/.agent-team'}${he === 'windows' ? '\\' : '/'}tools" --save-exact --no-audit --no-fund playwright@${PLAYWRIGHT}`
  return [tools, he === 'windows' ? `$env:PLAYWRIGHT_BROWSERS_PATH="${at}\\browsers"; node "${cli}" install chromium` : `PLAYWRIGHT_BROWSERS_PATH=${at}/browsers node ${cli} install chromium`]
}
const cli = { windows: 'orca', linux: 'orca-ide', macos: 'orca' }
const agents = he => `${he === 'windows' ? '' : 'sudo '}npm install -g @openai/codex@${CODEX} @anthropic-ai/claude-code@${CLAUDE}`

export function guide(he) {
  const [tools, chromium] = browser(he)
  return [
    { so: 1, ten: 'Chuẩn bị máy', ma: ['dia', 'ngu'], loi: ['Cần trống ít nhất 10 GB. Máy không được tự ngủ khi cắm điện.', sleep[he][0], ...(he === 'macos' ? ['Máy Mac mới cần cài Homebrew và nạp PATH cho zsh trước khi chạy các lệnh brew, node, npm.'] : [])], lenh: [{ cho: 'Tắt chế độ ngủ', lenh: sleep[he][1] }, ...(he === 'macos' ? homebrew : [])] },
    { so: 2, ten: 'Mạng', ma: ['mang'], loi: ['Máy phải vào cùng mạng Tailscale với máy chủ. Đăng nhập Tailscale bằng tài khoản của bạn.'], lenh: [{ cho: 'Cài Tailscale', lenh: network[he] }] },
    { so: 3, ten: 'Tài khoản cho agent', ma: ['tai-khoan'], loi: ['Agent chạy bằng một tài khoản riêng của máy, không có quyền quản trị và không có dữ liệu cá nhân.', user[he][0]], lenh: user[he][1] ? [{ cho: 'Tạo tài khoản', lenh: user[he][1] }] : [] },
    { so: 4, ten: 'Orca', ma: ['orca'], loi: [orca[he][0], 'Máy nhận việc qua Orca: mỗi ticket một worktree riêng, bạn mở Orca là thấy agent đang làm gì.', 'Muốn xem máy này từ Orca trên máy khác hoặc điện thoại: ở máy này vào Settings, Remote Orca Servers, tạo liên kết ghép máy rồi mở ở máy kia. Liên kết đó như mật khẩu, không gửi qua chat.'], lenh: orca[he][1] },
    { so: 5, ten: 'Công cụ', ma: ['git', 'trinh-duyet'], loi: ['Cần Node 22.13 trở lên và Git. Cài hai công cụ này bằng tài khoản quản trị.', ...(he === 'macos' ? ['Khi chuyển sang tài khoản agent trên Mac Apple Silicon, chạy lại lệnh nạp PATH ở bước 1 nếu Terminal báo thiếu node hoặc npm.'] : []), 'Hai lệnh sau chạy bằng tài khoản agent.'], lenh: [{ cho: 'Cài Node và Git', lenh: node[he] }, { cho: 'Cài Playwright', lenh: tools }, { cho: 'Cài trình duyệt chụp ảnh', lenh: chromium }] },
    { so: 6, ten: 'Tài khoản AI', ma: ['ai'], loi: ['Đăng nhập trong Orca, ngay trên máy này, bằng tài khoản agent. Không chép tệp đăng nhập từ máy khác.', 'Mỗi hãng thêm được nhiều tài khoản: chạy lại lệnh cho từng tài khoản. Máy chọn tài khoản còn nhiều hạn mức nhất và tự đổi khi một tài khoản hết. Bạn tắt từng tài khoản được ở dòng của máy.', 'Chỉ cần đăng nhập hãng của model bạn chọn cho bước sửa.', ...(he === 'windows' ? [] : ['Lệnh đầu cần quyền quản trị nên chạy bằng tài khoản quản trị của máy. Các lệnh sau chạy bằng tài khoản agent.'])],
      lenh: [{ cho: 'Cài chương trình của Codex và Claude', lenh: agents(he) }, { cho: 'Thêm tài khoản Codex', lenh: `${cli[he]} account add --agent codex` }, { cho: 'Thêm tài khoản Claude', lenh: `${cli[he]} account add --agent claude` }, { cho: 'Xem tài khoản và hạn mức', lenh: `${cli[he]} account list` }] },
    { so: 7, ten: 'Kết nối', ma: [], loi: ['Bấm "Thêm máy" để lấy lệnh cài. Chạy lệnh đó bằng tài khoản agent' + (he === 'windows' ? ', trong PowerShell.' : ', trong Terminal.'), 'Lệnh dùng được một lần, trong 15 phút, cho một máy.'], lenh: [] },
    { so: 8, ten: 'Xử lý lỗi', ma: [], loi: ['Mục nào chưa đạt thì sửa trên máy đó. Trong lúc chờ duyệt, máy tự kiểm lại mỗi phút và kết quả hiện ngay trên trang này.',
      ...(he === 'macos' ? ['"command not found: brew / node / npm": cài Homebrew và chạy lại lệnh nạp PATH ở bước 1 trên tài khoản đang mở Terminal.'] : []),
      '"Không tới được cổng máy": Tailscale chưa bật, hoặc cổng máy trên máy chủ chưa chạy.', '"Lệnh cài đã dùng, đã hủy hoặc quá 15 phút": tạo lệnh mới.',
      '"Orca đang tắt": mở Orca bằng tài khoản agent. Việc đang làm được giữ và làm tiếp khi Orca chạy lại.',
      'Việc mẫu không đạt: đọc lý do ở dòng của máy, sửa, rồi bấm "Kiểm lại".'], lenh: [{ cho: 'Tự kiểm trên máy', lenh: he === 'windows' ? 'node "$HOME\\.agent-team\\app\\agent-team\\machines\\worker.mjs" kiem' : 'node ~/.agent-team/app/agent-team/machines/worker.mjs kiem' }] },
  ]
}
/** For the machine itself: one use, one machine. */
export const installCommand = (he, url, code) => he === 'windows'
  ? `irm ${url}/cai.mjs -OutFile "$env:TEMP\\cai-may.mjs"; node "$env:TEMP\\cai-may.mjs" ${url} ${code}`
  : `curl -fsS ${url}/cai.mjs -o ~/.cai-may.mjs && node ~/.cai-may.mjs ${url} ${code}`

const REPO_URL = 'https://github.com/SotaThao/Listener-ticket.git'

/** Server installation guide for macOS (LaunchAgents) and Linux (systemd + bwrap). */
export function serverGuide(he) {
  if (he === 'macos') {
    return [
      {
        so: 1,
        ten: 'Chuẩn bị tài khoản & tắt ngủ máy',
        loi: [
          'Dùng một tài khoản macOS chuẩn riêng đã đăng nhập vào giao diện, không dùng sudo khi chạy bộ cài.',
          'Máy chủ chỉ điều phối và phục vụ trang Admin: không cần cài Orca, Playwright hay công cụ AI (Codex, Claude). Các công cụ đó chỉ cài ở máy trạm.',
          'Máy Mac mới cần cài Homebrew và nạp PATH cho zsh trước khi cài các gói nền.',
        ],
        lenh: [
          { cho: 'Tắt chế độ ngủ máy (chạy bằng tài khoản quản trị)', lenh: sleep.macos[1] },
          ...homebrew,
        ],
      },
      {
        so: 2,
        ten: 'Cài công cụ nền & mạng Tailscale',
        loi: [
          'Cần Node 22.13 trở lên (khuyến nghị 24), Python 3.11+ có venv, Git, GitHub CLI (gh) và Tailscale.',
          'Lấy IPv4 Tailscale (100.x.x.x) để mở trang Admin và cổng máy trạm trong tailnet. Nếu chỉ chạy cục bộ trên máy này thì dùng 127.0.0.1 (cổng máy trạm sẽ tắt).',
        ],
        lenh: [
          { cho: 'Cài Node, Python, Git và GitHub CLI', lenh: 'brew install node python@3.12 git gh' },
          { cho: 'Cài Tailscale', lenh: network.macos },
          { cho: 'Xem IPv4 Tailscale của máy Mac', lenh: 'tailscale ip -4' },
        ],
      },
      {
        so: 3,
        ten: 'Tải mã nguồn & cài đặt máy chủ',
        loi: [
          'Chạy bằng tài khoản macOS chuẩn (không dùng sudo). Bộ cài tự tạo Python venv riêng (Telethon, Pillow), dựng 2 LaunchAgent (agent-team và agent-team-admin) và hỏi đặt mật khẩu Admin 2 lần.',
          'Thay <IP_TAILSCALE> bằng địa chỉ IPv4 ở bước 2. Toàn bộ cấu hình và dữ liệu nằm trong ~/Library/Application Support/AgentTeam/.',
        ],
        lenh: [
          { cho: 'Tải mã nguồn nhánh staging', lenh: `git clone -b staging ${REPO_URL} ~/agent-team-src && cd ~/agent-team-src` },
          { cho: 'Cài bản phát hành vào staged', lenh: 'bash deploy/agent-team/install-agent-team-macos.sh install --dia-chi <IP_TAILSCALE> --cong-admin 8788 --cong-may 8790' },
          { cho: 'Bật 2 dịch vụ LaunchAgent', lenh: 'bash deploy/agent-team/install-agent-team-macos.sh enable' },
          { cho: 'Kiểm tra trạng thái dịch vụ', lenh: 'bash deploy/agent-team/install-agent-team-macos.sh status' },
        ],
      },
      {
        so: 4,
        ten: 'Vận hành, nâng cấp & quay lại bản trước',
        loi: [
          'Mở trang Admin tại http://<IP_TAILSCALE>:8788/ để kết nối GitHub, Telegram, thêm dự án và thêm máy trạm (cổng 8790).',
          'Cấu hình API model tại ~/Library/Application Support/AgentTeam/config/models.json cho các bot điều phối/phân tích; việc sửa mã giao cho máy trạm (macOS không dùng bwrap).',
          'Khi nâng cấp, kéo mã mới rồi chạy lại install và enable: bộ cài tự sao lưu SQLite (giữ tối đa 5 bản) và tự quay về bản trước nếu lỗi.',
        ],
        lenh: [
          { cho: 'Nâng cấp từ mã nguồn mới nhất', lenh: 'cd ~/agent-team-src && git pull && bash deploy/agent-team/install-agent-team-macos.sh install && bash deploy/agent-team/install-agent-team-macos.sh enable' },
          { cho: 'Quay lại bản trước nếu cần', lenh: 'bash deploy/agent-team/install-agent-team-macos.sh rollback' },
          { cho: 'Tạm tắt 2 dịch vụ (giữ nguyên dữ liệu)', lenh: 'bash deploy/agent-team/install-agent-team-macos.sh disable' },
        ],
      },
    ]
  }
  return [
    {
      so: 1,
      ten: 'Chuẩn bị máy chủ Linux & công cụ nền',
      loi: [
        'Cần máy Linux có systemd, bubblewrap (bwrap), Node 22.13 trở lên (khuyến nghị 24), Python 3.11+, Git, GitHub CLI (gh) và Tailscale.',
        'Máy chủ chỉ điều phối và chạy trang Admin: không cần cài Orca, Playwright hay công cụ AI (Codex, Claude).',
      ],
      lenh: [
        { cho: 'Cài Node 24 và Git', lenh: node.linux },
        { cho: 'Cài bubblewrap, Python venv và GitHub CLI', lenh: 'sudo apt-get update && sudo apt-get install -y bubblewrap python3-venv gh' },
        { cho: 'Cài Tailscale và xem IPv4', lenh: `${network.linux} && tailscale ip -4` },
      ],
    },
    {
      so: 2,
      ten: 'Tải mã nguồn & chạy bộ cài (cần sudo)',
      loi: [
        'Bộ cài dựng 2 dịch vụ systemd độc lập (agent-team.service và agent-team-admin.service), lưu dữ liệu tại /data/agent-team và không đụng vào dịch vụ cũ trên máy.',
        'Thay <IP_TAILSCALE> bằng địa chỉ IPv4 Tailscale của máy chủ.',
      ],
      lenh: [
        { cho: 'Tải mã nguồn nhánh staging', lenh: `git clone -b staging ${REPO_URL} ~/agent-team-src && cd ~/agent-team-src` },
        { cho: 'Cài bản phát hành vào staged', lenh: 'sudo bash deploy/agent-team/install-agent-team.sh install --dia-chi <IP_TAILSCALE> --cong-admin 8788 --cong-may 8790' },
        { cho: 'Bật 2 dịch vụ systemd', lenh: 'sudo bash deploy/agent-team/install-agent-team.sh enable' },
        { cho: 'Kiểm tra trạng thái dịch vụ', lenh: 'sudo bash deploy/agent-team/install-agent-team.sh status' },
      ],
    },
    {
      so: 3,
      ten: 'Vận hành, nâng cấp & quay lại bản trước',
      loi: [
        'Mở trang Admin tại http://<IP_TAILSCALE>:8788/ qua mạng Tailscale để kết nối GitHub, Telegram, dự án và máy trạm.',
        'Nâng cấp bằng cách kéo mã mới rồi chạy lại install và enable; nếu bản mới lỗi, bộ cài tự động quay về bản trước.',
      ],
      lenh: [
        { cho: 'Quay lại bản trước nếu cần', lenh: 'sudo bash deploy/agent-team/install-agent-team.sh rollback' },
        { cho: 'Tạm tắt 2 dịch vụ (giữ nguyên dữ liệu)', lenh: 'sudo bash deploy/agent-team/install-agent-team.sh disable' },
      ],
    },
  ]
}
