# BOLA-scanner

**BOLA-scanner** là công cụ dòng lệnh (CLI) được xây dựng bằng Python nhằm tự động hóa quy trình kiểm thử và phát hiện dấu hiệu **Broken Object Level Authorization (BOLA/IDOR)** trong các ứng dụng Web/API.

Công cụ hỗ trợ khám phá endpoint, thu thập HTTP traffic từ nhiều tài khoản thử nghiệm, phân tích vị trí chứa object identifier, sinh và thực hiện test case kiểm thử chéo tài khoản. Kết quả được phân tích dựa trên HTTP response và tổng hợp thành báo cáo trên CLI và JSON.

> **Project status:** Đang phát triển. Các chức năng chính đang được hoàn thiện và đánh giá trên môi trường Web/API thử nghiệm.

## 1. Chức năng chính

### 1.1. Khám phá và thu thập dữ liệu

- **Scoped Crawling:** Tự động khám phá các liên kết nội bộ trong phạm vi domain/host được cấu hình, có giới hạn số trang và độ sâu crawl.
- **HTTP Traffic Collection:** Sử dụng Playwright để thu thập HTTP request và response phát sinh trong quá trình duyệt web.
- **Request Normalization:** Chuẩn hóa URL và loại bỏ request trùng lặp dựa trên HTTP method, URL và request body.
- **OpenAPI/Swagger Parser:** Đọc đặc tả OpenAPI/Swagger từ file hoặc URL được cấu hình để trích xuất thông tin endpoint, method, parameter, request body và response.

### 1.2. Phân tích và sinh test case

- **Authentication Context:** Quản lý phiên làm việc riêng biệt cho từng tài khoản thử nghiệm.
- **Sensitive Data Redaction:** Che giấu các thông tin nhạy cảm như token, cookie, password và authorization.
- **Identifier Analysis:** Phân tích request để nhận diện các vị trí có khả năng chứa object identifier trong URL path, query parameter và JSON body.
- **Test Case Generation:** Tự động sinh test case bằng cách sử dụng identifier thu thập từ các tài khoản thử nghiệm khác nhau, ưu tiên kiểm thử chéo tài khoản.

### 1.3. Thực thi và phân tích kết quả

- **Test Execution:** Sử dụng HTTPX để thực hiện các test case trong phạm vi cho phép và duy trì ngữ cảnh xác thực tương ứng.
- **Response Comparison:** So sánh HTTP status code, cấu trúc JSON và thông tin object trong response.
- **BOLA Analysis:** Phân tích kết quả truy cập chéo tài khoản để nhận diện dấu hiệu BOLA và lưu lại bằng chứng.
- **Reporting:** Tổng hợp kết quả kiểm thử, phân loại dấu hiệu BOLA và xuất báo cáo trên CLI và JSON.

## 2. Công nghệ sử dụng

| Công nghệ | Mục đích |
|---|---|
| Python | Ngôn ngữ phát triển chính |
| Playwright | Tự động hóa trình duyệt và thu thập HTTP traffic |
| HTTPX | Gửi HTTP request phục vụ kiểm thử API |
| PyYAML | Hỗ trợ đọc đặc tả OpenAPI/Swagger |
| pytest | Kiểm thử các thành phần của chương trình |
| Docker | Xây dựng môi trường kiểm thử |

## 3. Quy trình hoạt động

BOLA-scanner thực hiện quy trình kiểm thử theo các bước:

1. **API Discovery:** Nhận URL mục tiêu, cấu hình phạm vi và khám phá các endpoint thông qua quá trình duyệt web.
2. **Traffic Collection:** Thu thập HTTP request/response phát sinh trong các phiên làm việc với tài khoản thử nghiệm.
3. **Request Normalization:** Chuẩn hóa dữ liệu và loại bỏ request trùng lặp.
4. **Identifier Analysis:** Phân tích request để nhận diện các vị trí có khả năng chứa object identifier.
5. **Test Case Generation:** Sử dụng identifier của các tài khoản khác nhau để tự động sinh test case kiểm thử chéo.
6. **Test Execution:** Kiểm tra phạm vi và thực hiện các test case bằng HTTPX trong ngữ cảnh tài khoản tương ứng.
7. **Response Analysis:** So sánh status code, cấu trúc response và thông tin object để phân tích dấu hiệu BOLA.
8. **Reporting:** Tổng hợp kết quả, bằng chứng và xuất báo cáo trên CLI và JSON.

## 4. Cấu trúc dự án

```text
BOLA-scanner/
├── analyzer/
│   ├── identifier_analyzer.py
│   ├── test_case_generator.py
│   └── response_comparator.py
│
├── auth/
│   ├── auth_manager.py
│   ├── session.py
│   └── providers/
│       ├── bearer.py
│       ├── cookie.py
│       └── custom_headers.py
│
├── collector/
│   ├── normalizer.py
│   └── openapi_parser.py
│
├── crawler/
│   ├── crawler.py
│   └── network_collector.py
│
├── executor/
│   └── test_executor.py
│
├── reporter/
│   ├── __init__.py
│   └── report_generator.py
│
├── tests/
│   ├── test_auth_manager.py
│   ├── test_crawler.py
│   ├── test_identifier_analyzer.py
│   ├── test_normalizer.py
│   ├── test_openapi_parser.py
│   ├── test_test_case_generator.py
│   ├── test_test_executor.py
│   ├── test_response_comparator.py
│   └── test_report_generator.py
│
├── data/
│   ├── network_traffic.json
│   ├── openapi_spec.json
│   ├── identifiers_and_test_cases.json
│   ├── test_execution.json
│   └── bola_report.json
│
├── config.json
├── main.py
├── requirements.txt
└── README.md
```

**Chức năng các thành phần:**

- `crawler/`: Khám phá website và thu thập HTTP traffic.
- `collector/`: Chuẩn hóa request và phân tích đặc tả OpenAPI/Swagger.
- `auth/`: Quản lý authentication và session cho các tài khoản thử nghiệm.
- `analyzer/`: Phân tích identifier, sinh test case và so sánh response.
- `executor/`: Kiểm tra điều kiện an toàn và thực thi test case bằng HTTPX.
- `reporter/`: Tổng hợp và xuất báo cáo kết quả.
- `tests/`: Chứa các kiểm thử tự động cho những thành phần của công cụ.
- `data/`: Lưu dữ liệu thu thập và kết quả thực thi, phân tích.

## 5. Cài đặt

### 5.1. Yêu cầu

- Python 3.10 trở lên.
- Git.
- Trình duyệt Chromium được Playwright hỗ trợ.
- Docker Desktop nếu sử dụng môi trường kiểm thử crAPI.

### 5.2. Tải source code

```bash
git clone <repository-url>
cd BOLA-scanner
```

### 5.3. Tạo môi trường ảo

```bash
python -m venv .venv
```

Trên Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 5.4. Cài đặt thư viện

```bash
pip install -r requirements.txt
```

### 5.5. Cài đặt Chromium

```bash
python -m playwright install chromium
```

## 6. Cấu hình

Các thông số của công cụ được quản lý thông qua file `config.json`.

### 6.1. Cấu hình mục tiêu và phạm vi

```json
{
    "target_url": "http://localhost:8888/",
    "scope": {
        "allowed_domains": [
            "localhost"
        ]
    },
    "allowed_hosts": [
        "localhost"
    ]
}
```

- `target_url`: URL mục tiêu cần kiểm thử.
- `allowed_domains`: Danh sách domain được phép crawl.
- `allowed_hosts`: Danh sách host được phép gửi request kiểm thử.

### 6.2. Cấu hình crawl

```json
{
    "crawl": {
        "max_pages": 30,
        "max_depth": 2,
        "timeout_ms": 10000,
        "network_wait_timeout_ms": 2000,
        "network_quiet_ms": 1000,
        "network_quiet_timeout_ms": 10000
    }
}
```

Các thông số trên giới hạn số trang, độ sâu crawl và thời gian chờ khi thu thập traffic.

### 6.3. Cấu hình authentication

Công cụ hỗ trợ cấu hình nhiều tài khoản thử nghiệm:

```json
{
    "auth": {
        "accounts": {
            "test_user_a": {
                "custom_headers": {}
            },
            "test_user_b": {
                "custom_headers": {}
            }
        },
        "defaults": {
            "cookie": "auto",
            "capture_authorization": true,
            "bearer_token_env": null,
            "custom_headers": {}
        }
    }
}
```

- `accounts`: Danh sách tài khoản thử nghiệm.
- `cookie`: Cơ chế sử dụng cookie của phiên trình duyệt.
- `capture_authorization`: Cho phép thu thập Authorization header từ request phù hợp.
- `bearer_token_env`: Tên biến môi trường chứa Bearer token nếu cần.
- `custom_headers`: Các HTTP header bổ sung.

Người dùng cần đăng nhập bằng từng tài khoản trong phiên trình duyệt tương ứng.

Không lưu mật khẩu, token hoặc cookie thực tế trực tiếp trong repository.

### 6.4. Cấu hình OpenAPI

```json
{
    "openapi": {
        "url": null,
        "file": null
    }
}
```

Có thể sử dụng đặc tả OpenAPI từ URL hoặc file cục bộ. Nếu không có đặc tả, công cụ vẫn có thể thực hiện các chức năng dựa trên HTTP traffic thu thập được.

### 6.5. Cấu hình thực thi test case

```json
{
    "execution": {
        "enabled": true,
        "allow_mutation": false,
        "allowed_methods": [
            "GET",
            "HEAD",
            "OPTIONS"
        ],
        "max_requests": 50,
        "delay_ms": 500,
        "timeout_ms": 10000,
        "max_response_body": 100000
    }
}
```

Ý nghĩa:

- `enabled`: Bật hoặc tắt thực thi test case.
- `allow_mutation`: Cho phép hoặc không cho phép request có khả năng thay đổi dữ liệu.
- `allowed_methods`: Các HTTP method được phép thực thi.
- `max_requests`: Giới hạn số lượng test case được chọn để thực thi.
- `delay_ms`: Khoảng thời gian chờ giữa các request.
- `timeout_ms`: Thời gian chờ tối đa của một request.
- `max_response_body`: Giới hạn kích thước response body được thu thập.

**Lưu ý:** Mặc định công cụ chỉ cho phép các HTTP method an toàn GET, HEAD và OPTIONS. Không bật `allow_mutation` nếu chưa có sự cho phép rõ ràng.

## 7. Sử dụng

### 7.1. Chuẩn bị môi trường kiểm thử

Có thể sử dụng OWASP crAPI làm môi trường thử nghiệm.

Khởi động crAPI bằng Docker Compose theo hướng dẫn của dự án:

https://github.com/OWASP/crAPI

Đảm bảo ứng dụng có thể truy cập tại URL đã khai báo trong `config.json`.

Tạo ít nhất hai tài khoản thử nghiệm và chuẩn bị dữ liệu object riêng biệt cho từng tài khoản.

### 7.2. Khởi chạy chương trình

Tại thư mục gốc của project:

```powershell
python main.py
```

Chương trình sẽ lần lượt:

1. Khởi tạo phiên trình duyệt cho từng tài khoản.
2. Thu thập HTTP traffic trong quá trình duyệt web.
3. Chuẩn hóa và lưu các request.
4. Phân tích identifier và sinh test case.
5. Thực thi các test case được phép.
6. Phân tích response và nhận diện dấu hiệu BOLA.
7. Hiển thị báo cáo trên CLI và lưu kết quả JSON.

Trong quá trình chạy, người dùng cần đăng nhập và thao tác trên trình duyệt theo yêu cầu của chương trình.

### 7.3. Chạy kiểm thử tự động

Sử dụng pytest:

```powershell
python -m pytest -q
```

## 8. Kết quả đầu ra

Các dữ liệu và báo cáo được lưu trong thư mục `data/`.

| File | Nội dung |
|---|---|
| `network_traffic.json` | HTTP request/response đã thu thập và chuẩn hóa |
| `openapi_spec.json` | Thông tin đặc tả OpenAPI/Swagger nếu được cấu hình |
| `identifiers_and_test_cases.json` | Identifier được nhận diện và test case được sinh |
| `test_execution.json` | Kết quả thực thi test case và HTTP response |
| `bola_report.json` | Báo cáo phân tích dấu hiệu BOLA và bằng chứng |

### 8.1. Phân loại kết quả

Công cụ sử dụng ba trạng thái để tổng hợp kết quả:

| Trạng thái | Ý nghĩa |
|---|---|
| `potential_bola` | Có dấu hiệu truy cập thành công object thuộc tài khoản khác và tìm thấy identifier tương ứng trong response |
| `needs_review` | Có kết quả cần kiểm tra thêm nhưng chưa đủ bằng chứng để phân loại |
| `not_indicated` | Không quan sát thấy dấu hiệu BOLA theo các điều kiện phân tích hiện tại |

Các trạng thái trên phục vụ sàng lọc và hỗ trợ kiểm thử. `potential_bola` không đồng nghĩa với việc đã xác nhận chắc chắn tồn tại lỗ hổng.

### 8.2. Báo cáo CLI

Báo cáo hiển thị các thông tin chính:

- Tổng số test case.
- Số test case đã phân tích.
- Số trường hợp có dấu hiệu BOLA.
- Số trường hợp cần xem xét thêm.
- Số trường hợp chưa ghi nhận dấu hiệu.
- Endpoint, tài khoản gửi request và tài khoản sở hữu object.
- HTTP status code và bằng chứng identifier trong response.

### 8.3. Báo cáo JSON

File `bola_report.json` lưu kết quả phân tích dưới dạng JSON, bao gồm phần tổng hợp và danh sách kết quả chi tiết.

Dữ liệu này có thể được sử dụng để kiểm tra, đối chiếu và đánh giá kết quả kiểm thử.

## 9. An toàn và giới hạn

BOLA-scanner được thiết kế để sử dụng trong môi trường kiểm thử được cho phép.

Các nguyên tắc an toàn:

- Chỉ kiểm thử hệ thống mà người sử dụng có quyền thực hiện kiểm thử.
- Giới hạn crawl và request trong phạm vi đã cấu hình.
- Sử dụng các tài khoản thử nghiệm riêng biệt.
- Mặc định không thực hiện request có khả năng làm thay đổi dữ liệu.
- Giới hạn số lượng và tốc độ gửi request.
- Che giấu thông tin xác thực và dữ liệu nhạy cảm trong kết quả lưu trữ.
- Không commit token, cookie, password hoặc thông tin xác thực vào Git.

**Một số giới hạn của công cụ:**

- Khả năng khám phá endpoint phụ thuộc vào các liên kết và request phát sinh trong quá trình duyệt.
- Một số endpoint yêu cầu thao tác hoặc cơ chế xác thực đặc thù có thể không được thu thập đầy đủ.
- Việc nhận diện identifier dựa trên các quy tắc phân tích nên có thể bỏ sót một số trường hợp.
- Phân tích response dựa trên status code, cấu trúc và thông tin object không thể xác nhận mọi trường hợp BOLA.
- Kết quả cần được kiểm tra và xác minh thêm trước khi kết luận về lỗ hổng.

## 10. Hướng phát triển

- Mở rộng khả năng khám phá endpoint và xử lý các dạng authentication khác nhau.
- Cải thiện nhận diện object identifier trong request và response.
- Nâng cao khả năng so sánh response và phân tích dấu hiệu BOLA.
- Đánh giá công cụ trên các Web/API thử nghiệm có và không có BOLA.
- Thống kê trường hợp phát hiện đúng, báo nhầm và bỏ sót.
- Hoàn thiện kiểm thử hồi quy, tài liệu hướng dẫn và kịch bản demo.

---

**BOLA-scanner** — Python-based tool for automated BOLA/IDOR testing.