# Phân tích video ngắn Bilibili

Ứng dụng web đọc dữ liệu đã cào từ PostgreSQL, tính thống kê bằng Python và hiển thị bảng, biểu đồ. Website chỉ có chức năng xem, lọc, phân tích và xuất dữ liệu; khởi động website không chạy crawler.

Dữ liệu hiện tại: **500 tài khoản, 5.000 video, 100.046 bình luận/phản hồi và 1.564.587 danmaku**. Video dài 1–599 giây. Danmaku là bình luận chạy trên màn hình theo thời điểm phát video.

## Chạy project

Máy cần Python 3.12+, Node.js 22+ và Docker Compose. Môi trường đang dùng Python 3.14 và Node.js 24.

```bash
# Chạy từ thư mục gốc của project.
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m backend.utils.init_env
npm ci --prefix frontend
npm run build --prefix frontend
.venv/bin/python -m backend.utils.start
```

Mở **http://127.0.0.1:8000**. Script khởi động PostgreSQL bằng Docker Compose rồi chạy Uvicorn phục vụ API và frontend đã build. Ctrl+C dừng web server, dữ liệu trong volume PostgreSQL vẫn còn. Cấu hình khởi tạo được lưu trong `.env`; [mẫu cấu hình](.env.example) chỉ chứa giá trị minh họa.

Khi sửa frontend, chạy lại `npm run build --prefix frontend`. Khi sửa Python, dừng và chạy lại server. Để phát triển với cập nhật tự động, dùng hai terminal:

```bash
# Terminal 1
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2
npm run dev --prefix frontend
```

Frontend phát triển ở http://127.0.0.1:5173, tự chuyển request `/api` sang port 8000. Tài liệu API tương tác ở http://127.0.0.1:8000/docs.

## Tech stack hiện tại

| Phần | Công nghệ | Tác dụng |
| --- | --- | --- |
| Giao diện | React 19, TypeScript 5.8 | Component, trạng thái trang, kiểm tra kiểu dữ liệu |
| Điều hướng | React Router 7 | Chuyển trang và giữ bộ lọc trong URL |
| Build/dev | Vite 6 | Biên dịch frontend, server phát triển và proxy API |
| Giao diện trực quan | CSS thuần, Lucide React | Bố cục responsive và icon; không dùng Tailwind |
| Biểu đồ web | Apache ECharts 6, echarts-wordcloud | Biểu đồ tương tác, tooltip, zoom và word cloud |
| API | Python, FastAPI, Uvicorn, Pydantic 2 | HTTP API, kiểm tra tham số và chạy server |
| Lưu dữ liệu chính | PostgreSQL 17, SQLAlchemy 2, psycopg 3 | Bảng quan hệ, truy vấn và giao dịch |
| Phân tích | Pandas, NumPy, SciPy | Tổng hợp dữ liệu, thống kê và tương quan |
| Tạo biểu đồ | Pyecharts 2, Matplotlib 3 | Pyecharts tạo cấu hình ECharts/HTML; Matplotlib xuất PNG |
| Xử lý văn bản | Jieba, SQLite | Tách từ tiếng Trung và lưu chỉ mục tần suất theo video |
| Thu thập dữ liệu | Playwright, HTTPX | Trình duyệt và HTTP client của pipeline crawler riêng |
| Kiểm tra | Pytest, Playwright | Kiểm tra logic, API và hành vi giao diện |
| Hạ tầng local | Docker Compose | Chạy PostgreSQL và giữ dữ liệu trong volume |

Phiên bản npm chính xác được khóa trong [package-lock.json](frontend/package-lock.json). Các gói Python khai báo trong [requirements.txt](backend/requirements.txt); file này dùng khoảng phiên bản, không phải lockfile.

## Cấu trúc và luồng chạy

```text
short-video-analytics/
├── README.md                 Hướng dẫn chạy và học project
├── .env.example              Mẫu biến môi trường
├── .auth/                    Phiên đăng nhập crawler local, không đưa vào Git
├── .gitignore                Quy tắc loại file local khỏi Git
├── docker-compose.yml        PostgreSQL local
├── backend/
│   ├── main.py               Tạo FastAPI và phục vụ frontend
│   ├── config.py             Cấu hình và đường dẫn
│   ├── schemas.py            Cấu hình/validation cho crawler
│   ├── requirements.txt      Thư viện Python
│   ├── api/                  HTTP endpoint
│   ├── database/             Schema, kết nối, thao tác ghi
│   ├── analytics/            Tính toán, xử lý từ và phân loại game
│   ├── visualization/        Biểu đồ và báo cáo HTML
│   ├── crawler/              Pipeline cào dữ liệu, chạy riêng
│   └── utils/                Lệnh khởi động, tạo index và xuất dữ liệu
├── frontend/
│   ├── src/                  Mã React/TypeScript/CSS
│   ├── index.html            Trang HTML gốc
│   ├── package.json          Dependency và lệnh npm
│   ├── package-lock.json     Khóa phiên bản npm
│   ├── tsconfig.json         Cấu hình TypeScript
│   ├── vite.config.ts        Build và proxy phát triển
│   └── dist/                 Kết quả build tự sinh
├── tests/                    Test logic, API và trình duyệt
├── data/
│   ├── raw/                  Phản hồi gốc đã lưu khi thu thập
│   ├── processed/            Index văn bản và hồ sơ xử lý
│   └── exports/              CSV xuất dữ liệu
└── logs/                     Log chạy và kết quả kiểm tra
```

Luồng một trang phân tích:

```text
URL + bộ lọc
  → React page → useApi → GET /api/analytics/{module}
  → FastAPI → SQLAlchemy → PostgreSQL
  → Pandas/NumPy/SciPy → Pyecharts tạo cấu hình biểu đồ
  → JSON → React hiển thị kết quả/bảng → ECharts vẽ chart
```

Báo cáo HTML dùng cùng kết quả phân tích với trang web. Chỉ mục SQLite là dữ liệu dẫn xuất giúp truy vấn từ nhanh hơn; PostgreSQL vẫn giữ văn bản gốc. Nếu chỉ mục thiếu hoặc cũ, phân tích tự đọc lại nguồn gốc.

## Tác dụng từng file frontend

Các đường dẫn trong bảng đều mở được file tương ứng.

| File | Tác dụng |
| --- | --- |
| [index.html](frontend/index.html) | Chứa phần tử `root`, tiêu đề trang và entry script. |
| [package.json](frontend/package.json) | Khai báo thư viện và các lệnh `dev`, `build`, `preview`. |
| [package-lock.json](frontend/package-lock.json) | Ghi cây dependency và phiên bản chính xác để `npm ci` cài lặp lại được. |
| [tsconfig.json](frontend/tsconfig.json) | Bật TypeScript strict, kiểm tra biến/tham số không dùng. |
| [vite.config.ts](frontend/vite.config.ts) | Plugin React, proxy `/api`, tách bundle chart riêng. |
| [main.tsx](frontend/src/main.tsx) | Mount React vào DOM, bật StrictMode và BrowserRouter. |
| [App.tsx](frontend/src/App.tsx) | Menu, khung desktop/mobile, route trang và lazy loading. |
| [styles.css](frontend/src/styles.css) | Toàn bộ CSS: màu, bảng, bộ lọc, biểu đồ, drawer và responsive. |
| [Overview.tsx](frontend/src/pages/Overview.tsx) | Tổng số dữ liệu, mức phụ thuộc video nổi bật, bản đồ cơ hội nội dung và liên kết phân tích. |
| [Explorer.tsx](frontend/src/pages/Explorer.tsx) | Dùng chung cho danh sách tài khoản và video; lọc, sắp xếp, phân trang và mở chi tiết. |
| [TextExplorer.tsx](frontend/src/pages/TextExplorer.tsx) | Danh sách bình luận/danmaku; thống kê phạm vi, bộ lọc riêng, xuất CSV và biểu đồ danmaku. |
| [Analytics.tsx](frontend/src/pages/Analytics.tsx) | Dùng chung cho các trang thống kê, tương quan, so sánh, thời gian, tương tác, văn bản và chất lượng dữ liệu. |
| [UI.tsx](frontend/src/components/UI.tsx) | Component dùng lại: Loading, ErrorState, Empty, PageHeader, Panel, Metric, DataTable, TablePanel, Pagination. |
| [Chart.tsx](frontend/src/components/Chart.tsx) | Tạo/hủy ECharts, đưa option từ backend vào chart, theo dõi thay đổi kích thước. |
| [Filters.tsx](frontend/src/components/Filters.tsx) | Bộ lọc video: từ khóa, game, phân khu, thời gian, tài khoản, thời lượng và lượt xem. |
| [RecordDetail.tsx](frontend/src/components/RecordDetail.tsx) | Drawer chi tiết, liên kết tài khoản/video/bình luận, thread trả lời và phân bố danmaku. |
| [useApi.ts](frontend/src/hooks/useApi.ts) | Hook quản lý data/loading/error, hủy request cũ khi đổi bộ lọc và hỗ trợ refresh. |
| [api.ts](frontend/src/services/api.ts) | Gọi `fetch` tới API và chuyển lỗi HTTP thành thông báo có thể hiển thị. |
| [index.ts](frontend/src/types/index.ts) | Kiểu dữ liệu TypeScript cho API: Analysis, ChartData, Row, Options, PageData. |
| [format.ts](frontend/src/utils/format.ts) | Định dạng số/ngày, tên cột và tạo file CSV tải xuống từ bảng phân tích. |

## Tác dụng từng file backend

| File | Tác dụng |
| --- | --- |
| [main.py](backend/main.py) | Tạo FastAPI, mở kết nối/schema lúc startup, CORS, API chỉ đọc, lỗi DB và phục vụ frontend đã build. |
| [config.py](backend/config.py) | Đọc biến môi trường, xác định thư mục gốc và các hằng số của pipeline thu thập. |
| [schemas.py](backend/schemas.py) | Từ khóa ban đầu và `JobConfig` kiểm tra cấu hình task crawler. Website không dùng task này. |
| [requirements.txt](backend/requirements.txt) | Danh sách thư viện Python cho backend, crawler và test. |
| [api/routes.py](backend/api/routes.py) | Health, lựa chọn bộ lọc, danh sách tài khoản/video, phân tích, CSV và PNG. Loại metadata xử lý nội bộ khỏi phản hồi web. |
| [api/assets.py](backend/api/assets.py) | Danh sách/thống kê/CSV bình luận và danmaku, chi tiết record, thread trả lời và timeline. |
| [database/models.py](backend/database/models.py) | Định nghĩa Account, Video, Comment, Danmaku; bảng Job/JobLog, Candidate, Archive, StageState phục vụ lịch sử/pipeline thu thập; ràng buộc và index. |
| [database/session.py](backend/database/session.py) | SQLAlchemy engine/session, dependency `get_db`, tạo schema và bổ sung cột/index còn thiếu. |
| [database/repository.py](backend/database/repository.py) | Upsert dữ liệu crawler, bảo toàn dữ liệu thiếu, xử lý ký tự NUL mà PostgreSQL không lưu trực tiếp được. |
| [analytics/visual_business.py](backend/analytics/visual_business.py) | Diễn giải business dưới từng visual: ý nghĩa, bước tiếp theo, bằng chứng mở rộng; bổ sung chỉ số so sánh và kiểm soát phạm vi mẫu. |
| [analytics/decision_views.py](backend/analytics/decision_views.py) | Gộp biểu đồ theo câu hỏi kinh doanh: độ phủ × hành động, tham chiếu cùng điều kiện, mức phụ thuộc một tác phẩm, nguồn văn bản và độ phủ điểm tương tác. |
| [analytics/service.py](backend/analytics/service.py) | Đọc DataFrame, tính toàn bộ phân tích, ghép bảng/kết quả và điều phối chart. Đây là file nên đọc đầu tiên khi học phần phân tích. |
| [analytics/text_index.py](backend/analytics/text_index.py) | Tách từ Jieba, đếm từ theo video/nguồn, tạo SQLite index và kiểm tra index còn khớp dữ liệu hay không. |
| [analytics/games.py](backend/analytics/games.py) | Từ điển tên/alias game và luật chọn game từ tiêu đề/tag. |
| [analytics/game_context.py](backend/analytics/game_context.py) | Bổ sung game theo mô tả, ngữ cảnh kênh và hồ sơ đã kiểm tra; lưu bằng chứng, phiên bản và dấu vân tay đầu vào. |
| [analytics/game_context_reviews.json](backend/analytics/game_context_reviews.json) | 622 quyết định phân loại còn thiếu từ đợt rà soát. Giữ lại để việc chạy lại không mất kết quả. Không hiển thị hồ sơ này trên UI. |
| [analytics/progress.py](backend/analytics/progress.py) | Đếm tiến độ, độ đầy đủ và checkpoint của pipeline; dùng bởi worker và snapshot CLI, không phải trang dashboard thu thập. |
| [visualization/charts.py](backend/visualization/charts.py) | Hàm tạo bar, line, scatter, distribution, heatmap và word cloud, cùng bố cục/tooltip. |
| [visualization/report.py](backend/visualization/report.py) | Xuất cùng biểu đồ, insight business, số liệu nổi bật và bằng chứng có thể mở rộng như trên web. |
| [crawler/client.py](backend/crawler/client.py) | HTTPX + trình duyệt Playwright, phản hồi trang/API công khai, kiểm tra phiên đăng nhập và giới hạn truy cập. |
| [crawler/channels.py](backend/crawler/channels.py) | Tìm tài khoản, lấy danh sách video, xác minh điều kiện, chọn video và bổ sung chi tiết. |
| [crawler/normalize.py](backend/crawler/normalize.py) | Chuẩn hóa số, thời gian, thời lượng và video detail; kiểm tra chủ video và điều kiện thời lượng. |
| [crawler/texts.py](backend/crawler/texts.py) | Lấy bình luận/reply và danmaku từng phần, lưu checkpoint, xử lý timeout và hồi phục khi tải trang. |
| [crawler/danmaku.py](backend/crawler/danmaku.py) | Giải mã binary protobuf của danmaku bằng varint và wire fields. |
| [crawler/worker.py](backend/crawler/worker.py) | Tiến trình riêng đọc job trong DB, chạy pipeline, ghi log, pause và checkpoint. Khởi động web không gọi file này. |
| [crawler/probe.py](backend/crawler/probe.py) | CLI chẩn đoán khả năng truy cập HTTP/browser, ghi tóm tắt endpoint và trường quan sát được. |
| [utils/start.py](backend/utils/start.py) | Một lệnh chạy Docker PostgreSQL + Uvicorn; xử lý dừng server. |
| [utils/init_env.py](backend/utils/init_env.py) | Tạo `.env` local nếu chưa có; không ghi đè cấu hình sẵn có. |
| [utils/cache.py](backend/utils/cache.py) | Cache kết quả phân tích 30 giây, gộp request giống nhau và giới hạn số mục. |
| [utils/classify_games.py](backend/utils/classify_games.py) | CLI xem trước/áp dụng phân loại game, giữ nhãn gốc, ghi audit và CSV đồng nhất. |
| [utils/index_assets.py](backend/utils/index_assets.py) | Tạo index PostgreSQL cho tra cứu/sắp xếp văn bản và tìm chuỗi bằng `pg_trgm`. |
| [utils/index_texts.py](backend/utils/index_texts.py) | Entry CLI xây lại SQLite index bằng `text_index.py`. |
| [utils/snapshot.py](backend/utils/snapshot.py) | Kiểm tra dữ liệu và xuất audit cùng CSV tài khoản/video từ một snapshot DB nhất quán. |

Các file `__init__.py` tại [backend](backend/__init__.py), [api](backend/api/__init__.py), [database](backend/database/__init__.py), [analytics](backend/analytics/__init__.py), [visualization](backend/visualization/__init__.py), [crawler](backend/crawler/__init__.py), [utils](backend/utils/__init__.py) đánh dấu package Python. Chúng rỗng có chủ đích.

## Test và cách chạy

```bash
.venv/bin/python -m pytest -q
npm run build --prefix frontend

# Sau khi đã bật web app:
.venv/bin/python tests/browser_smoke.py
.venv/bin/python tests/browser_visuals.py

# Tự tạo schema PostgreSQL riêng rồi xóa sau khi chạy:
PYTHONPATH=. .venv/bin/python tests/browser_assets.py
```

| File | Nội dung kiểm tra |
| --- | --- |
| [conftest.py](tests/conftest.py) | Fixture DB/schema riêng cho test; tách dữ liệu giả khỏi dữ liệu đã thu thập. |
| [test_integration.py](tests/test_integration.py) | API list/filter/export, tính toán và chế độ chỉ đọc. |
| [test_visual_business.py](tests/test_visual_business.py) | Insight business tại từng visual, mẫu nhỏ/thiếu, ba loại mục tiêu, mức phụ thuộc video nổi bật, timeline đúng phạm vi và HTML. |
| [test_decision_views.py](tests/test_decision_views.py) | Cùng tập video trên hai trục, tham chiếu loại trừ chính nhóm đang xét, độ phủ ghép mẫu, thiếu dữ liệu, chuẩn hóa nguồn văn bản và giới hạn số visual. |
| [test_analysis_workspace.py](tests/test_analysis_workspace.py) | Tổng quan, tương quan tài khoản, tháng thiếu dữ liệu, index từ, HTML và ẩn metadata nội bộ khỏi web. |
| [test_assets.py](tests/test_assets.py) | Bình luận/danmaku: filter, pagination, thống kê, thread, chi tiết và CSV. |
| [test_games.py](tests/test_games.py) | Luật tên game, audit, ngưỡng mẫu, phân bố và heatmap. |
| [test_game_context.py](tests/test_game_context.py) | Phân loại ngữ cảnh, CS2/CSGO, fingerprint, chạy lại không đổi và loại nội dung tổng hợp khỏi ranking game. |
| [test_normalize.py](tests/test_normalize.py) | Chuyển kiểu, thời gian, dữ liệu thiếu và video detail hợp lệ. |
| [test_worker.py](tests/test_worker.py) | Pipeline kênh, chọn video, qualification, giới hạn số lượng, checkpoint và phục hồi worker. |
| [test_authentication.py](tests/test_authentication.py) | Lưu/kiểm tra phiên đăng nhập và phản hồi khi phiên không hợp lệ. |
| [test_closed_comments.py](tests/test_closed_comments.py) | Phân biệt bình luận bị đóng và lỗi tải bình luận. |
| [test_comment_limit.py](tests/test_comment_limit.py) | Giới hạn bình luận tính cả phản hồi và tránh đếm trùng ID. |
| [test_comment_timeouts.py](tests/test_comment_timeouts.py) | Timeout, retry, checkpoint và dừng thu thập bình luận. |
| [test_danmaku.py](tests/test_danmaku.py) | Giải mã danmaku và dữ liệu binary lỗi. |
| [test_scroll_recovery.py](tests/test_scroll_recovery.py) | Hồi phục khi scroll timeout; seek đúng bên trong đoạn danmaku cuối. |
| [test_text_storage.py](tests/test_text_storage.py) | Giữ dữ liệu gốc khi nội dung chứa ký tự NUL. |
| [browser_smoke.py](tests/browser_smoke.py) | 8 trang đang hiển thị trên desktop/mobile, bộ lọc, export, lỗi JavaScript và ẩn các trang database. |
| [browser_assets.py](tests/browser_assets.py) | Luồng UI tương tác trên dữ liệu test: phân trang, reply, drawer, liên kết, CSV, mobile. |
| [benchmark_assets.py](tests/benchmark_assets.py) | Benchmark tùy chọn trên 100.000 dòng giả, trong schema riêng; không cần cho lần chạy app bình thường. |

## Dữ liệu, biểu đồ và cách hiểu kết quả

- Tài khoản: tên/ID, mô tả, avatar, follower, following, số video và các trường nền tảng công khai được.
- Video: ID/chủ video, tiêu đề, mô tả, tag, nhãn game, thời điểm đăng, thời lượng, lượt xem, thích, coin, lưu, chia sẻ, bình luận, danmaku và URL.
- Bình luận: nội dung, lượt thích, ID cha/gốc, số reply, thời điểm đăng/thu thập.
- Danmaku: nội dung, vị trí phát, thông tin phần video và metadata công khai.

Với toàn bộ dữ liệu hiện tại, UI hiển thị 14 visual trên 8 trang. Mỗi visual ghép những thước đo cùng trả lời một câu hỏi: độ phủ với lưu/chia sẻ/tặng xu; độ phủ với mức phụ thuộc một tác phẩm; biểu hiện theo tháng với lượng video/tài khoản; mật độ danmaku với tỷ lệ video có danmaku ở cùng tiến độ. Insight business nằm dưới từng visual, bằng chứng và bảng chi tiết có thể mở rộng. Không có tab insight riêng; bốn trang database tiếp tục được ẩn nhưng mã nguồn vẫn được giữ.

Tỷ lệ tương tác = `(like + coin + favorite + share + comment + danmaku) / view × 100%`, chỉ tính khi đủ sáu trường và lượt xem lớn hơn 0. Bản đồ cơ hội dùng cùng những video có lượt xem dương và đủ ba trường favorite/share/coin trên cả hai trục; chỉ số hành động được tính cho từng video rồi lấy trung vị nhóm. So sánh game cần tối thiểu 10 video cùng hợp lệ và 3 tài khoản, các nhóm khác cần 10 video; hướng được nhấn mạnh ưu tiên có ≥30 video/≥5 tài khoản. Thiếu dữ liệu không được tính là 0. Game tổng hợp, công cụ/ngành game và nội dung ngoài game không tham gia ranking từng game.

Góc nhìn cùng điều kiện so từng video với trung vị các nhóm khác trong cùng khoảng tuổi video và nhóm quy mô follower; khi so tài khoản/thời lượng còn ghép theo game, khi so quy mô thì dùng game và tuổi video. Chính nhóm đang xét bị loại khỏi tập tham chiếu. Mỗi tập tham chiếu cần ≥10 video/≥3 tài khoản; kết quả chỉ hiện khi ghép được ≥10 video và ≥50% video có lượt xem của nhóm. Đây là đối chiếu mô tả trên mẫu hiện tại, không phải tác động nhân quả hay doanh thu. Các nhóm không ghép được vẫn có trong bảng gốc; nhóm ghép một phần có số lượng và độ phủ riêng trong bảng tham chiếu.

Từ phổ biến mặc định hiển thị số lần xuất hiện gốc; có thể đổi sang số lần trên mỗi 1.000 văn bản của chính nguồn đó. Tooltip giữ cả số gốc, số văn bản nguồn và mật độ. Chọn 6 từ đứng đầu mỗi nguồn rồi gộp để đối chiếu, loại từ giao diện “回复” khỏi phần gợi ý chủ đề. Chuẩn hóa xử lý chênh lệch lượng văn bản, không suy ra số người, cảm xúc hay nhu cầu mua hàng. Trang văn bản và chất lượng dữ liệu phân biệt số đếm tương tác nền tảng, số văn bản đã lưu và video có số đếm dương nhưng chưa có văn bản; thiếu văn bản không được hiểu là không có tương tác.

Kiểm tra độc lập các visual mặc định bằng `.venv/bin/python -m backend.utils.audit_visuals --output data/exports/visual-audit.json`. Lệnh chỉ đọc, dùng dữ liệu SQL gốc để đối chiếu tập video, các chỉ số và tọa độ hiển thị. Phạm vi là toàn bộ DB với các lựa chọn mặc định; các bộ lọc và đơn vị khác được kiểm tra riêng trong test API/trình duyệt.

Mỗi kênh có 10 video được chọn theo lượt xem tại thời điểm thu thập, không phải mẫu ngẫu nhiên của cả Bilibili. Biểu đồ thời gian là phân bố theo thời điểm đăng, không phải lịch sử tăng lượt xem. Danmaku theo tiến độ video không phải biểu đồ giữ chân người xem. Pyecharts HTML tải script từ CDN, nên mở chart trong báo cáo cần mạng.

Một số trường nền tảng không trả về được giữ NULL. Hiện tại mẫu có 5.000 video, trong khi yêu cầu bài tập trước đó là 10.000; thiếu 5.000 video và không được bù bằng dữ liệu giả.

Lệnh bảo trì chạy riêng khi cần:

```bash
.venv/bin/python -m backend.utils.snapshot
.venv/bin/python -m backend.utils.index_assets
.venv/bin/python -m backend.utils.index_texts
.venv/bin/python -m backend.utils.classify_games --context       # Chỉ xem trước
.venv/bin/python -m backend.utils.classify_games --context --apply
```

[CSV tài khoản](data/exports/accounts.csv), [CSV video](data/exports/videos.csv), [phân loại đã xử lý](data/exports/game-classification-resolved.csv) và [audit](data/processed/game-classification-audit.json) là dữ liệu/kết quả xử lý, không phải file code thừa. File chỉ mục `data/processed/text-analysis.sqlite3` phục vụ hiệu năng. `frontend/dist`, `node_modules`, `.venv`, cache Python và log là file sinh ra khi chạy/cài; không cần đọc chúng để hiểu code. Dữ liệu PostgreSQL thực nằm trong Docker volume `postgres_data`, không nằm trong CSV.

## Thứ tự đọc để học

1. Đọc [main.tsx](frontend/src/main.tsx) → [App.tsx](frontend/src/App.tsx) → [Overview.tsx](frontend/src/pages/Overview.tsx) để hiểu render và route.
2. Đọc [useApi.ts](frontend/src/hooks/useApi.ts) → [api.ts](frontend/src/services/api.ts) → [routes.py](backend/api/routes.py) để theo một request.
3. Đọc [models.py](backend/database/models.py) và [session.py](backend/database/session.py) để hiểu bảng, khóa ngoại và SQLAlchemy session.
4. Đọc [service.py](backend/analytics/service.py) → [decision_views.py](backend/analytics/decision_views.py) → [charts.py](backend/visualization/charts.py) → [Chart.tsx](frontend/src/components/Chart.tsx) để hiểu dữ liệu trở thành chart như thế nào.
5. Đọc [channels.py](backend/crawler/channels.py) → [client.py](backend/crawler/client.py) → [normalize.py](backend/crawler/normalize.py) → [repository.py](backend/database/repository.py) để hiểu pipeline cào và lưu dữ liệu.
6. Chạy một test tương ứng rồi thay một bộ lọc hoặc chỉ số nhỏ; đối chiếu request trong tab Network với câu SQL và kết quả DataFrame.
