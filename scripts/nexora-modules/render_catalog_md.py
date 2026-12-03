"""Render the human-readable Nexora module catalog (Vietnamese) from the merged v2 JSON.

Usage: python render_catalog_md.py <catalog.json> <out.md>
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
c = json.loads(src.read_text(encoding='utf-8'))
be = c['be']
web, app = c['fe']['webapp'], c['fe']['app']
web_ids = {m['id'] for m in web['modules']}
app_ids = {m['id'] for m in app['modules']}


def cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def kw(m, n=6):
    return ', '.join(m.get('keywords', [])[:n])


def be_links(m, n=4):
    return ', '.join(f"{l['be']} ({l['endpoints']})" for l in m.get('be_modules', [])[:n]) or '—'


def fe_table(mods):
    rows = ['| Module | Tên | Route (trích) | Module BE được gọi (số endpoint) |', '|---|---|---|---|']
    for m in mods:
        rows.append(f"| `{m['id']}` | {cell(m['name_vi'])} | {cell(', '.join(m.get('routes', [])[:3]))} | {cell(be_links(m))} |")
    return rows


def eps(part):
    total = sum(len(m.get('api_endpoints', [])) for m in part['modules'])
    return total, total - sum(part['unmatched_endpoints'].values())


out = []
w = out.append
w('# Danh mục module Nexora (BE + FE Webapp + FE App)\n')
w('**noissue · v1.0.0 · 02/12/2026 · Owner AlexChu · Trạng thái: khảo sát lại theo nhánh gốc mới nhất, chờ Owner duyệt**\n')
w('Danh mục giúp assistant chọn đúng nền tảng, phân loại case vào đúng tính năng của Nexora, rồi chỉ tìm code trong đường dẫn của module đó thay vì cả repo. Xem [Product Doc](../01-product/code-repro-noissue_product_261202_v1.0.0.md) §3.\n')
w('- Dữ liệu máy đọc: [code-repro-noissue_module-catalog_261202_v1.0.0.json](code-repro-noissue_module-catalog_261202_v1.0.0.json)')
w('- Script sinh lại: `scripts/nexora-modules/` (xem README trong thư mục).\n')

w('## 1. Tóm tắt\n')
w('| | BE | FE · Webapp | FE · App |')
w('|---|---|---|---|')
w(f"| Repo · nhánh gốc | `{be['repo']}` · `{be['branch']}` | `{web['repo']}` · `{web['branch']}` | `{app['repo']}` · `{app['branch']}` |")
w(f"| Commit đã khảo sát | `{be['commit']}` | `{web['commit']}` | `{app['commit']}` |")
w('| Chạy ở đâu | API .NET 8 | Trình duyệt | App iOS/Android (Capacitor) |')
w(f"| Số module | {len(be['modules'])} | {len(web['modules'])} | {len(app['modules'])} |")
w('| Độ phủ | 46/46 thư mục Features, 3.331/3.331 file feature, 305/305 controller, 400/400 entity, 50/50 job | 2.909/2.995 file; phần còn lại là UI/hook/util dùng chung | 2.859/2.943 file; phần còn lại là UI/hook/util dùng chung |')
we, wm = eps(web)
ae, am = eps(app)
w(f"| Endpoint FE khớp route BE | — | {wm}/{we} | {am}/{ae} |")
w('')
w('Mỗi module có: tên tiếng Việt, tóm tắt nghiệp vụ, vai người dùng, **từ khoá** (có dạng không dấu và nhãn UI), **đường dẫn code**, route màn hình (FE) hoặc route API (BE), entity, tài liệu sẵn có trong repo, module liên quan. Module FE có `platforms` và `be_modules` (module BE nó gọi, kèm số endpoint). Module BE có `fe_modules.webapp` và `fe_modules.app`.\n')

w('## 2. Cách assistant dùng danh mục\n')
w('1. **Chọn nền tảng FE:** "trên app", "iPhone", "Android", "cập nhật app", "thông báo đẩy" → App (`app-master`). "Trên web", "trình duyệt", "máy tính" → Webapp (`master`). Chưa rõ thì xét cả hai.')
w('2. So từ khoá, route, tên màn hình với danh mục của nền tảng đó, chọn 1–3 module khớp nhất (FE hoặc BE).')
w('3. Từ module FE đi sang `be_modules` (và ngược lại) để có đủ luồng FE → API → BE.')
w('4. Chỉ tìm và đọc code trong `fe_paths` / `be_paths` của các module đã chọn, trên đúng nhánh của nền tảng.')
w('5. Không khớp module nào, hoặc tìm trong module không thấy: mở rộng ra cả repo và ghi rõ trong mục Evidence.\n')

w(f"## 3. BE `{be['repo']}` · `{be['branch']}` — theo nhóm nghiệp vụ\n")
groups = defaultdict(list)
for m in be['modules']:
    groups[m.get('domain', 'platform')].append(m)
for dom in sorted(groups):
    w(f'### {dom} ({len(groups[dom])})\n')
    w('| Module | Tên | Từ khoá (trích) | FE Webapp gọi tới | FE App gọi tới |')
    w('|---|---|---|---|---|')
    for m in groups[dom]:
        f = m.get('fe_modules', {})
        w(f"| `{m['id']}` | {cell(m['name_vi'])} | {cell(kw(m))} | {cell(', '.join(f.get('webapp', [])[:4]))} | {cell(', '.join(f.get('app', [])[:4]))} |")
    w('')

w(f"## 4. FE · Webapp — `{web['branch']}` @ `{web['commit']}`\n")
only_web = [m for m in web['modules'] if m['id'] not in app_ids]
w(f"{len(web['modules'])} module, trong đó {len(web['modules']) - len(only_web)} dùng chung với App và {len(only_web)} chỉ có trên Webapp.\n")
w('### 4.1 Chỉ có trên Webapp\n')
out.extend(fe_table(only_web))
w('')
w('### 4.2 Dùng chung với App\n')
out.extend(fe_table([m for m in web['modules'] if m['id'] in app_ids]))
w('')

w(f"## 5. FE · App — `{app['branch']}` @ `{app['commit']}`\n")
only_app = [m for m in app['modules'] if m['id'] not in web_ids]
w(f"{len(app['modules'])} module, trong đó {len(app['modules']) - len(only_app)} dùng chung với Webapp (cùng id, đường dẫn kiểm trên nhánh `{app['branch']}`) và {len(only_app)} chỉ có trên App.\n")
w('### 5.1 Chỉ có trên App\n')
w('| Module | Tên | Từ khoá (trích) | Module BE được gọi (số endpoint) |')
w('|---|---|---|---|')
for m in only_app:
    w(f"| `{m['id']}` | {cell(m['name_vi'])} | {cell(kw(m, 8))} | {cell(be_links(m))} |")
w('')
w('### 5.2 Dùng chung với Webapp\n')
out.extend(fe_table([m for m in app['modules'] if m['id'] in web_ids]))
w('')

w('## 6. Khác biệt Webapp và App\n')
w('- Hai nhánh tách từ cùng gốc, hiện lệch nhau hàng trăm commit theo mỗi chiều. App được đồng bộ từ `master` theo đợt (các nhánh `app/sync-*`, `ios/master-sync*`).')
w(f"- **Chỉ Webapp:** {', '.join(f'`{m}`' for m in sorted(m['id'] for m in only_web))}. Đây là tính năng mới trên `master`, chưa đồng bộ sang App.")
w(f"- **Chỉ App:** {', '.join(f'`{m}`' for m in sorted(m['id'] for m in only_app))}. Đây là lớp native: shell Capacitor, thông báo đẩy OneSignal, cập nhật OTA (Capgo) và chặn bản iOS cũ, camera/ảnh/QR.")
w('- **Cùng module nhưng khác code**, ví dụ: `pos-tickets-checkout` trên Webapp có thêm thẻ phương thức/tổng thanh toán; `public-booking` trên App có trang `PublicBookingPage.tsx`; `community-chat` trên App có thêm quản lý vòng đời kết nối hub.')
w('- Vì vậy assistant phải đọc code trên đúng nhánh của nền tảng, và ghi nhánh đã đọc trong Evidence.\n')

w('## 7. Điểm cần lưu ý từ khảo sát\n')
w('- **Không có logic đặt cọc cho booking.** BE không có "cọc/deposit" cho POS booking hay voice booking. "Deposit" chỉ có ở Community (ca làm thêm, chính sách nhóm) và TaxIQ. Từ khoá "cọc" vẫn gắn vào `pos-booking` để bot trả lời đúng là chưa có tính năng này.')
w('- **Tính năng mới trên `master` BE (526448c):** vòng quay may mắn (`pos-spin-wheel`, mặc định tắt bằng toggle hệ thống), danh bạ doanh nghiệp (`business-listings`: import bằng API key, tìm kiếm public, chủ tiệm nhận trang), link gọn `@handle` và thẻ chia sẻ (`public-links-share-cards`), bán sản phẩm/thu khác tại POS (trong `pos-direct-checkout`).')
w('- **Thư mục dùng chung nhiều module.** `Pos/Orders` là lõi POS, nhiều module POS cùng trỏ vào. `Merchant/Commands|Queries`, `Staff/Commands|Queries`, `TaxIq/Owner/Commands` được tách theo tên command/query.')
w('- **11 controller dùng chung** cho nhiều module, ví dụ `MerchantNexoraVoiceController` (6 module AI Hub), `PosCheckoutController` (4 module), `CustomerAppController` (app khách và spin wheel).')
w('- **Từ dễ nhầm giữa module:** "coupon/ưu đãi" (POS khuyến mãi và Community deals), "tip" (Touch, POS ticket, TaxIQ), "booking" (POS, voice, trợ lý khách). Trường `related` nối các module này.')
w('- **Khoảng 20 controller không có `[Route]`**, dùng mặc định `api/v1/[controller]`, ví dụ `/api/v1/authentication`, `/api/v1/userprofile`.')
w('- **`frontend/` trong repo BE là app riêng** (VLINKPAY Admin portal và website public cũ), không phải Webapp hay App.')
w('- **FE gọi nhiều backend:** ngoài Nexora BE còn VLINKPAY (`/gifthubs/...` cho gift card) và SignalR `/hubs/community-chat`. Module `pos-gift-card`, `homepage-public`, `app-native-shell`, `app-camera-media` không có liên kết BE Nexora.')
w('- **Đường đăng ký push device** trên App có thể bị đổi bằng biến build `VITE_PUSH_DEVICE_REGISTER_PATH`; danh mục ghi giá trị mặc định `/api/v1/UserProfile/push-device`.')
w('- **BE có sẵn `docs/modules/system-function-map.md`** (12 nhóm chức năng, tiếng Việt), nên dùng kèm danh mục này.')
um = sorted(set(web['unmatched_endpoints']) | set(app['unmatched_endpoints']))
w(f"- **Endpoint FE chưa khớp route BE:** {', '.join(f'`{k}`' for k in um)}.\n")

w('## 8. Cập nhật danh mục\n')
w('Danh mục gắn với commit của từng nhánh gốc ghi ở §1. Khi Nexora thêm tính năng hoặc đổi cấu trúc thư mục, chạy lại script trong `scripts/nexora-modules/` cho cả ba nhánh và review diff. Một module FE chỉ có trên một nền tảng được đánh dấu bằng `platforms`; khi App đồng bộ tính năng từ Webapp thì đổi lại trường này. Ở GĐ1 việc này làm tay; bot ghi cảnh báo trong Evidence nếu đường dẫn của module không còn tồn tại ở commit đang đọc.\n')

w('## 9. Changelog\n')
w('| Thời gian | Phiên bản | Thay đổi |')
w('|---|---|---|')
w('| 02/12/2026 12:30 | v1.0.0 | Khảo sát đầu: 67 module BE (`6f439a4`), 73 module FE (`081cd61`), nối qua API. |')
w(f"| 02/12/2026 14:10 | v1.0.0 | FE tách theo nhánh gốc: Webapp `master` ({len(web['modules'])} module) và App `app-master` ({len(app['modules'])} module, có 4 module native). Khảo sát lại theo commit mới nhất: BE `{be['commit']}` ({len(be['modules'])} module, thêm spin wheel, business listings, public links), FE Webapp `{web['commit']}`, FE App `{app['commit']}`. |")
dst.write_text('\n'.join(out) + '\n', encoding='utf-8')
print('wrote', dst, len(out), 'lines')
