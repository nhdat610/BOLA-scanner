# BOLA-scanner

**BOLA-scanner** là công cụ dòng lệnh (CLI) viết bằng Python, hỗ trợ tự động hóa một phần quy trình kiểm thử nhằm phát hiện **dấu hiệu Broken Object Level Authorization (BOLA)** trong các ứng dụng Web/API.

Công cụ thực hiện khám phá endpoint trong phạm vi được cấu hình, thu thập HTTP traffic, phân tích vị trí có khả năng chứa object identifier, sinh và thực hiện test case kiểm thử chéo tài khoản, sau đó phân tích response và tạo báo cáo trên CLI/JSON.

> **Trạng thái:** Phiên bản project phục vụ kiểm thử và đánh giá trên các môi trường Web/API thử nghiệm. Kết quả `potential_bola` là dấu hiệu cần được kiểm tra, không tự động khẳng định lỗ hổng đã được xác nhận.

## 1. Chức năng

### Khám phá và thu thập

- **Scoped crawling:** Duyệt các liên kết trong phạm vi host được cấu hình; giới hạn số trang, độ sâu và thời gian chờ.
- **HTTP traffic collection:** Dùng Playwright để thu thập request/response phát sinh trong quá trình duyệt.
- **Request normalization:** Chuẩn hóa URL và loại bỏ request trùng dựa trên method, URL và request body.
- **OpenAPI/Swagger:** Đọc đặc tả từ file hoặc URL, phát hiện đặc tả trong traffic đã thu thập hoặc tìm tại các vị trí phổ biến trong phạm vi cho phép.

### Phân tích và kiểm thử

- **Authentication context:** Thu thập và sử dụng session riêng theo từng tài khoản thử nghiệm.
- **Sensitive data redaction:** Che giấu thông tin nhạy cảm như Authorization, cookie, token, password và secret trong dữ liệu được lưu.
- **Identifier analysis:** Phân tích request để tìm các vị trí có khả năng chứa object identifier trong URL path, query parameter và JSON body.
- **Test case generation:** Sinh test case từ identifier thu thập được, ưu tiên các trường hợp sử dụng identifier giữa những tài khoản khác nhau.
- **Test execution:** Dùng HTTPX thực hiện request theo phạm vi, HTTP method và giới hạn đã cấu hình. Với các request phù hợp, công cụ có thể gửi thêm request đối chứng bằng tài khoản sở hữu object và không kèm thông tin xác thực.
- **Response analysis:** Phân tích status code, nội dung/cấu trúc response và thông tin object để phân loại dấu hiệu.
- **Reporting and evaluation:** Tạo báo cáo JSON/CLI và đối chiếu báo cáo với ground truth để thống kê TP, FP, FN, TN cùng các trường hợp cần xem xét hoặc chưa kiểm thử.

## 2. Công nghệ

| Công nghệ | Vai trò |
|---|---|
| Python 3.10+ | Ngôn ngữ phát triển |
| Playwright | Tự động hóa trình duyệt, thu thập HTTP traffic |
| HTTPX | Gửi HTTP request khi thực hiện test case |
| PyYAML | Hỗ trợ đọc đặc tả OpenAPI/Swagger dạng YAML |
| pytest | Kiểm thử tự động |
| Docker | Khởi chạy môi trường thử nghiệm, ví dụ OWASP crAPI |

## 3. Quy trình hoạt động

1. Đọc cấu hình mục tiêu, host được phép và giới hạn crawl/kiểm thử.
2. Khởi tạo phiên trình duyệt cho từng tài khoản được cấu hình; người dùng đăng nhập và thao tác trên trình duyệt khi cần.
3. Crawl các liên kết trong phạm vi và thu thập HTTP request/response.
4. Chuẩn hóa, loại bỏ request trùng; đọc hoặc tự tìm đặc tả OpenAPI/Swagger nếu có.
5. Phân tích request để nhận diện vị trí có khả năng chứa identifier.
6. Sinh test case, ưu tiên kiểm thử chéo identifier giữa các tài khoản.
7. Kiểm tra điều kiện an toàn và thực thi test case bằng HTTPX.
8. Phân tích response, tạo báo cáo dấu hiệu BOLA và lưu dữ liệu phục vụ đánh giá.

## 4. Cấu trúc thư mục

```text
BOLA-scanner/
├── analyzer/
│   ├── case_generator.py
│   ├── identifier_analyzer.py
│   └── response_comparator.py
├── auth/
│   └── auth_manager.py
├── collector/
│   ├── normalizer.py
│   ├── openapi_parser.py
│   └── openapi_probe.py
├── configs/
│   ├── crapi.json
│   ├── realworld.json
│   └── toolshop.json
├── core/
│   ├── config.py
│   ├── redaction.py
│   └── scope.py
├── crawler/
│   ├── crawler.py
│   └── network_collector.py
├── data/
│   ├── crapi/
│   ├── realworld/
│   └── toolshop/
├── executor/
│   └── runner.py
├── ground_truth/
│   ├── crapi.json
│   ├── realworld.json
│   └── toolshop.json
├── reporter/
│   ├── evaluator.py
│   └── report_generator.py
├── tests/
├── config.example.json
├── main.py
├── pipeline.py
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

| Thành phần | Chức năng |
|---|---|
| `crawler/` | Crawl website và thu thập request/response bằng Playwright |
| `collector/` | Chuẩn hóa request, xử lý OpenAPI/Swagger và chủ động probe endpoint GET |
| `auth/` | Tạo header xác thực theo session và tài khoản |
| `core/` | Đọc cấu hình, kiểm tra scope và che dữ liệu nhạy cảm |
| `analyzer/` | Phân tích identifier, sinh test case và phân tích response |
| `executor/` | Kiểm tra điều kiện an toàn và thực thi test case bằng HTTPX |
| `reporter/` | Tạo báo cáo và đánh giá so với ground truth |
| `ground_truth/` | Danh sách endpoint và nhãn BOLA tham chiếu được xác minh thủ công |
| `data/` | Dữ liệu traffic, test case, kết quả thực thi, báo cáo và kết quả đánh giá |
| `tests/` | Các kiểm thử tự động cho những thành phần của project |

## 5. Cài đặt

### 5.1. Yêu cầu

- Python 3.10 trở lên.
- Git.
- Chromium do Playwright hỗ trợ.
- Docker Desktop nếu muốn chạy OWASP crAPI bằng Docker.

### 5.2. Tải mã nguồn và tạo môi trường ảo

```bash
git clone https://github.com/nhdat610/BOLA-scanner.git
cd BOLA-scanner
python -m venv .venv
```

Kích hoạt môi trường ảo trên Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Trên macOS/Linux:

```bash
source .venv/bin/activate
```

### 5.3. Cài đặt thư viện

```bash
python -m pip install -r requirements-dev.txt
python -m pip install -e .
python -m playwright install chromium
```

`pip install -e .` cài package theo chế độ phát triển và đăng ký entry point `bola-scanner`. Bạn vẫn có thể chạy trực tiếp bằng `python main.py`.

## 6. Cấu hình

Mỗi lần quét cần cung cấp một file JSON. Có thể bắt đầu từ `config.example.json` hoặc tham khảo `configs/crapi.json`, `configs/realworld.json` và `configs/toolshop.json`.

### 6.1. Mục tiêu và phạm vi

```json
{
  "target_url": "http://localhost:8888",
  "allowed_hosts": ["localhost:8888"]
}
```

- `target_url`: URL bắt đầu crawl.
- `allowed_hosts`: Danh sách host hoặc `host:port` được phép truy cập khi crawl và gửi request kiểm thử.

Không đưa hệ thống ngoài phạm vi được cấp phép vào danh sách này. Khi dùng `--target` để ghi đè URL, host của URL mới vẫn phải nằm trong `allowed_hosts`.

### 6.2. Crawl

Các tùy chọn trong `crawl` gồm:

| Khóa | Mặc định | Ý nghĩa |
|---|---:|---|
| `max_pages` | 30 | Số trang tối đa được crawl |
| `max_depth` | 2 | Độ sâu crawl tối đa |
| `timeout_ms` | 10000 | Thời gian chờ điều hướng trang |
| `network_wait_timeout_ms` | 2000 | Thời gian chờ traffic phát sinh |
| `network_quiet_ms` | 500 | Khoảng yên lặng để xem traffic đã ổn định |
| `network_quiet_timeout_ms` | 5000 | Thời gian chờ tối đa để traffic ổn định |
| `max_response_body` | 10000000 | Giới hạn response body thu thập |
| `headless` | `false` | Chạy trình duyệt ẩn giao diện nếu bật |
| `exclude_patterns` | đường dẫn logout/signout | Các biểu thức chính quy loại trừ URL khi crawl |

### 6.3. Tài khoản và authentication

Ví dụ cấu hình hai tài khoản:

```json
{
  "auth": {
    "accounts": {
      "test_user_a": {},
      "test_user_b": {}
    },
    "defaults": {
      "cookie": "auto",
      "capture_authorization": true,
      "bearer_token_env": null
    }
  }
}
```

- `accounts`: Các tài khoản/session cần thu thập traffic.
- `cookie`: Mặc định tự sử dụng cookie phù hợp được lấy từ phiên trình duyệt; đặt `false` nếu không muốn gửi cookie.
- `capture_authorization`: Cho phép sử dụng Authorization header thu thập từ traffic trình duyệt.
- `bearer_token_env`: Tên biến môi trường chứa token nếu cần cấp token qua môi trường.
- `custom_headers`: Header bổ sung cho tài khoản hoặc cấu hình mặc định.

- `login`: (tùy chọn, theo từng tài khoản) yêu cầu đăng nhập qua API để cấp lại token khi token trình duyệt hết hạn, ví dụ JWT của toolshop chỉ sống 300 giây. Scanner đăng nhập lại trước khi thăm dò OpenAPI, trước khi thực thi test case, và một lần nữa khi gặp 401 (tối thiểu cách nhau `min_interval_s`, mặc định 30 giây). Mật khẩu chỉ lấy từ biến môi trường:

```json
"test_user_a": {
  "login": {
    "url": "https://api.example.test/users/login",
    "method": "POST",
    "body": {"email": "${TEST_A_EMAIL}", "password": "${TEST_A_PASSWORD}"},
    "token_path": "access_token",
    "scheme": "Bearer",
    "hosts": ["api.example.test"],
    "min_interval_s": 30
  }
}
```

Các khóa đăng nhập hỗ trợ: `url`, `method` (`POST`, `PUT` hoặc `GET`; mặc định `POST`), `body`, `token_path` (mặc định `access_token`), `scheme` (mặc định `Bearer`), `hosts` và `min_interval_s` (mặc định 30 giây). Giá trị trong `body` có thể tham chiếu biến môi trường.

Giá trị header có thể tham chiếu biến môi trường theo dạng `${TEN_BIEN_MOI_TRUONG}`. Không ghi mật khẩu, token, cookie hoặc API key thật trực tiếp vào file cấu hình hay repository. Trong quá trình scan, cần đăng nhập đúng tài khoản trên phiên trình duyệt tương ứng nếu ứng dụng yêu cầu.

### 6.4. OpenAPI, sinh test case và phân tích

```json
{
  "openapi": {
    "url": null,
    "file": null,
    "auto_discover": true
  },
  "generation": {
    "max_per_group": 6
  },
  "analysis": {
    "same_data_threshold": 0.8,
    "partial_data_threshold": 0.5
  }
}
```

Có thể cấu hình `openapi.url` hoặc `openapi.file`, không cấu hình đồng thời cả hai. Nếu không chỉ định, công cụ có thể tìm đặc tả trong traffic đã thu thập và thử các vị trí OpenAPI phổ biến trong scope khi `auto_discover` được bật.

Khi tìm thấy đặc tả, scanner có thể chủ động probe các endpoint `GET` có đúng một path parameter. Với mỗi tài khoản, công cụ lấy identifier từ response collection của chính tài khoản, chỉ probe giá trị thuộc một tài khoản (loại bỏ identifier dùng chung), và ghi response thành traffic để tăng khả năng khám phá endpoint cùng sinh test case. Probe chỉ chạy khi `execution.enabled=true` và tuân thủ `allowed_hosts`, `allowed_methods`, scope và giới hạn an toàn.

### 6.5. Thực thi và giới hạn an toàn

```json
{
  "execution": {
    "enabled": true,
    "allow_mutation": false,
    "allowed_methods": ["GET", "HEAD", "OPTIONS"],
    "max_requests": 100,
    "delay_ms": 500,
    "timeout_ms": 10000,
    "max_response_body": 10000000,
    "controls": true
  }
}
```

- `enabled`: Bật/tắt thực thi test case.
- `allow_mutation`: Cho phép request có khả năng thay đổi dữ liệu; mặc định `false`.
- `allowed_methods`: Các HTTP method được phép.
- `max_requests`: Ngân sách request tối đa, bao gồm cả request đối chứng.
- `delay_ms`: Thời gian chờ giữa các request.
- `timeout_ms`: Timeout cho mỗi request.
- `max_response_body`: Giới hạn kích thước response body lưu lại.
- `controls`: Bật request đối chứng bằng tài khoản sở hữu object và request ẩn danh khi phù hợp.

Mặc định chỉ cho phép `GET`, `HEAD`, `OPTIONS`. Không bật `allow_mutation` hoặc thêm method có khả năng thay đổi dữ liệu nếu chưa có sự cho phép rõ ràng và môi trường kiểm thử phù hợp.

## 7. Sử dụng CLI

CLI có ba lệnh: `scan`, `report` và `evaluate`.

Sau khi chạy `pip install -e .`, có thể dùng cả `bola-scanner` hoặc `python main.py`:

```powershell
bola-scanner scan --config configs/crapi.json
python main.py scan --config configs/crapi.json
```

### 7.1. Quét mục tiêu

```powershell
python main.py scan --config configs/crapi.json
```

Có thể chỉ định thư mục lưu kết quả:

```powershell
python main.py scan --config configs/crapi.json --output-dir data/crapi
```

Hoặc ghi đè URL mục tiêu (host vẫn phải thuộc `allowed_hosts`):

```powershell
python main.py scan --config configs/crapi.json --target http://localhost:8888
```

Khi chạy, công cụ khởi tạo phiên trình duyệt cho từng tài khoản. Người kiểm thử cần đăng nhập và thao tác trên trình duyệt để tạo traffic phù hợp. Sau đó pipeline tự động phân tích, sinh test case, thực thi các request đủ điều kiện và tạo báo cáo.

### 7.2. Tạo lại báo cáo từ dữ liệu đã lưu

Lệnh `report` phân tích lại test case và kết quả thực thi đã có, không gửi request mới:

```powershell
python main.py report --config configs/crapi.json --output-dir data/crapi
```

### 7.3. Đánh giá với ground truth

Lệnh `evaluate` so sánh báo cáo scanner với danh sách endpoint tham chiếu được xác minh thủ công:

```powershell
python main.py evaluate `
  --report data/crapi/bola_report.json `
  --truth ground_truth/crapi.json `
  --traffic data/crapi/network_traffic.json `
  --output data/crapi/evaluate.json
```

Trên macOS/Linux có thể viết lệnh trên một dòng hoặc dùng dấu `\` để xuống dòng. `--traffic` là tùy chọn; khi cung cấp, evaluator có thể phân biệt endpoint không được khám phá với endpoint đã khám phá nhưng chưa được kiểm thử/phát hiện.

### 7.4. Tùy chọn log

Có thể thêm `--verbose` để xem log chi tiết hoặc `--quiet` để giảm log:

```powershell
python main.py scan --config configs/crapi.json --verbose
```

## 8. Dữ liệu đầu ra

Mặc định dữ liệu được lưu tại `data/<target-host>` hoặc thư mục chỉ định bằng `--output-dir`.

| File | Nội dung |
|---|---|
| `network_traffic.json` | Request/response thu thập và chuẩn hóa theo tài khoản |
| `openapi_spec.json` | Đặc tả OpenAPI nếu tìm thấy hoặc được cấu hình |
| `identifiers_and_test_cases.json` | Identifier được nhận diện, test case và thống kê sinh test case |
| `test_execution.json` | Kết quả thực thi, response và trạng thái từng test case |
| `bola_report.json` | Báo cáo phân tích dấu hiệu BOLA và bằng chứng |
| `evaluate.json` | Kết quả đối chiếu báo cáo với ground truth; chỉ được tạo khi chạy `evaluate` với `--output` |

### 8.1. Trạng thái trong báo cáo

| Trạng thái | Ý nghĩa |
|---|---|
| `potential_bola` | Có dấu hiệu truy cập được object thuộc tài khoản khác theo các tiêu chí phân tích hiện tại |
| `needs_review` | Có kết quả cần kiểm tra thêm, chưa đủ cơ sở để phân loại |
| `not_indicated` | Chưa quan sát thấy dấu hiệu BOLA theo các tiêu chí hiện tại |

Các trạng thái này hỗ trợ sàng lọc. Cần xem xét request, response, ngữ cảnh tài khoản và bằng chứng trước khi kết luận.

### 8.2. Đánh giá TP/FP/FN/TN

Lệnh `evaluate` sử dụng `ground_truth/*.json` làm nhãn tham chiếu. Các chỉ số được tính trên endpoint có trong ground truth:

- **True Positive (TP):** Endpoint được gắn nhãn có BOLA và scanner báo `potential_bola`.
- **False Positive (FP):** Endpoint được gắn nhãn không có BOLA nhưng scanner báo `potential_bola`.
- **False Negative (FN):** Endpoint được gắn nhãn có BOLA và scanner có verdict không phát hiện tương ứng (`not_indicated`).
- **True Negative (TN):** Endpoint được gắn nhãn không có BOLA và scanner báo `not_indicated`.

`needs_review` và `not_tested` được thống kê riêng; `not_tested` không được tính là FN. Các lý do phổ biến gồm method thay đổi dữ liệu chưa được bật, endpoint không được quan sát, hoặc request vượt ngân sách `max_requests`. Kết quả trên các endpoint không có trong ground truth không được tự động đưa vào ma trận TP/FP/TN/FN; các phát hiện trên những endpoint này cần được xem trực tiếp trong `bola_report.json`.

## 9. Đánh giá hiện tại

Các file dữ liệu và ground truth hiện có bao phủ ba môi trường thử nghiệm. Snapshot đánh giá gần đây nhất trong `data/*/evaluate.json`:

| Môi trường | Endpoint ground truth | Test case sinh | Test case thực hiện | TP | FP | FN | TN | needs_review | not_tested |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| OWASP crAPI | 8 | 17 | 17 | 2 | 0 | 2 | 2 | 1 | 1 |
| RealWorld API | 6 | 10 | 10 | 0 | 0 | 0 | 3 | 0 | 3 |
| Practice Software Testing (Toolshop) | 14 | 31 | 29 | 3 | 0 | 0 | 1 | 1 | 9 |
| **Tổng** | **28** | **58** | **56** | **5** | **0** | **2** | **6** | **2** | **13** |

Cách đọc kết quả:

- Ground truth có 10 endpoint được gắn nhãn có BOLA. Scanner phát hiện 5, bỏ sót 2 và chưa kiểm thử 3 (các method thay đổi dữ liệu trên Toolshop).
- Hai FN đều thuộc crAPI (`GET /workshop/api/shop/orders/{order_id}` và `GET /workshop/api/merchant/service_requests/{vin}`): dữ liệu đọc được cả khi không đăng nhập nên scanner coi là công khai.
- Trong 13 trường hợp `not_tested`, 12 là do method thay đổi dữ liệu và 1 do endpoint không xuất hiện trong traffic (`GET /users/{userId}` của Toolshop).
- `configs/crapi.json` bật `allow_mutation`; `configs/realworld.json` và `configs/toolshop.json` dùng mặc định chỉ đọc.

Các số liệu trên là kết quả của dữ liệu lưu kèm và không phải độ chính xác tổng quát của công cụ. Ground truth phụ thuộc vào phiên bản ứng dụng, traffic/phân tích, tài khoản và cấu hình kiểm thử.

Chạy lại lệnh đánh giá để tạo số liệu từ các file kết quả hiện có:

```powershell
python main.py evaluate --report data/crapi/bola_report.json --truth ground_truth/crapi.json --traffic data/crapi/network_traffic.json --output data/crapi/evaluate.json
python main.py evaluate --report data/realworld/bola_report.json --truth ground_truth/realworld.json --traffic data/realworld/network_traffic.json --output data/realworld/evaluate.json
python main.py evaluate --report data/toolshop/bola_report.json --truth ground_truth/toolshop.json --traffic data/toolshop/network_traffic.json --output data/toolshop/evaluate.json
```

## 10. Kiểm thử tự động

Cài đặt dependencies phát triển và chạy:

```powershell
python -m pytest -q
```

Các kiểm thử nằm trong `tests/`, bao phủ cấu hình, scope, authentication, crawler, thu thập và chuẩn hóa traffic, OpenAPI parser/probe, phân tích identifier, sinh test case, thực thi, so sánh response, đánh giá và tạo báo cáo.

## 11. An toàn và giới hạn

**Chỉ sử dụng BOLA-scanner trên hệ thống mà bạn sở hữu hoặc được cho phép kiểm thử.** Người vận hành chịu trách nhiệm cấu hình đúng target, host, tài khoản và giới hạn request.

- Chỉ đưa host được phép vào `allowed_hosts`.
- Sử dụng tài khoản và dữ liệu thử nghiệm; không dùng thông tin xác thực của người dùng thật.
- Mặc định không gửi request có khả năng làm thay đổi dữ liệu.
- Giới hạn số request, tốc độ gửi và kích thước response được lưu.
- Không commit token, cookie, password hoặc API key vào Git.
- Kiểm tra dữ liệu đã lưu trước khi chia sẻ báo cáo vì response có thể chứa thông tin nhạy cảm ngoài các trường được tự động che giấu.

Một số giới hạn hiện tại:

- Endpoint được khám phá phụ thuộc vào liên kết, thao tác và request phát sinh trong phiên trình duyệt; công cụ không đảm bảo tìm thấy toàn bộ endpoint của ứng dụng.
- Các luồng xác thực hoặc thao tác đặc thù có thể cần người kiểm thử thực hiện thủ công trên trình duyệt.
- Nhận diện identifier dựa trên quy tắc và dữ liệu quan sát được, do đó có thể bỏ sót các dạng identifier không phổ biến.
- So sánh response có thể gặp khác biệt do dữ liệu công khai, dữ liệu thay đổi theo thời gian hoặc nội dung cá nhân hóa.
- Ground truth chỉ bao phủ các endpoint được khai báo và xác minh thủ công; kết quả đánh giá không đại diện cho mọi endpoint hay mọi ứng dụng.
- Object đọc được mà không cần đăng nhập được coi là công khai, nên BOLA kèm thiếu xác thực bị bỏ sót.
- Nếu endpoint trả cùng một response chung chung (ví dụ chỉ có thông báo trạng thái) cho chủ sở hữu và tài khoản khác, scanner vẫn có thể báo `potential_bola` mức `high` dù response không chứa dữ liệu của object.
- `potential_bola` là dấu hiệu cần xác minh thủ công, không phải kết luận chắc chắn về lỗ hổng.

## 12. Hướng phát triển

- Mở rộng khả năng khám phá endpoint và hỗ trợ các luồng xác thực đa dạng hơn.
- Cải thiện nhận diện identifier và phân tích quan hệ giữa tài khoản với object.
- Nâng cao độ tin cậy của cơ chế so sánh response và giảm cảnh báo nhầm.
- Mở rộng bộ môi trường thử nghiệm và ground truth.
- Tiếp tục kiểm thử hồi quy, hoàn thiện hướng dẫn sử dụng và kịch bản demo.

---

**BOLA-scanner** — Python CLI for automated testing of BOLA indicators in authorized Web/API environments.