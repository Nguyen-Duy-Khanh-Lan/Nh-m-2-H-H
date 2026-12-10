# BehaviorVision — mã nguồn nhóm (bản dọn từ `BehaviorVision_V11_1_OnDinh.rar`)

Đây là **mã nguồn được giữ nguyên từ gói RAR của nhóm** để chia sẻ qua GitHub. Việc dọn dẹp loại bỏ môi trường cài đặt, video/cơ sở dữ liệu cục bộ và tài liệu phiên bản cũ; **không** lấy mã xử lý từ V11.10. Tên thư mục gốc là `BehaviorVision_V11_1_OnDinh`, nhưng một số file bên trong ghi nhãn các phiên bản mới hơn; nội dung được lấy **theo đúng file RAR**, không suy đoán phiên bản chỉ từ tên thư mục.

## Chức năng có trong mã nguồn

- **Camera AI** (`/`): camera của máy chạy Flask, ghi hình và phân tích hành vi.
- **Phân tích video** (`/analyze`): tải video lên, dùng Gemini hoặc Local AI (Ollama), theo dõi tiến độ.
- **Lịch sử & Báo cáo** (`/history`): xem các phiên đã lưu và kết quả phân tích.
- **System Monitor** (`/dashboard`): theo dõi CPU, RAM, GPU khi có nguồn đo và trạng thái tác vụ; có lịch sử đo khi dữ liệu đã được lưu.
- **Phòng thí nghiệm hiệu năng** (`/os-lab`): đo tài nguyên, thí nghiệm A/B, xem kết quả và xuất dữ liệu.
- **OS Autopilot**: chế độ điều phối tác vụ tùy chọn, không thay thế bộ lập lịch CPU của Windows.

Đồ án chỉ phân loại **5 nhóm hành vi**. Không còn yêu cầu phân loại biểu cảm trong các lượt xử lý mới. Kết quả AI phụ thuộc chất lượng video, khả năng của mô hình và máy chạy; trạng thái hoàn thành không bảo đảm luôn có sự kiện nhận diện.

## Yêu cầu để cài trên máy thành viên

- Windows 10/11; Python **3.12** hoặc **3.13** (script cài đặt hỗ trợ tự chọn).
- Kết nối mạng để cài gói Python và dùng Gemini (nếu chọn Gemini).
- Nếu muốn dùng **Local AI**: cài Ollama và tải `qwen3.5:4b`; chạy CPU có thể rất chậm. GPU/VRAM càng hạn chế thì khả năng xử lý video và thời gian phản hồi càng chịu ảnh hưởng.
- Có quyền truy cập camera của **máy đang chạy Flask** nếu dùng Camera AI.

## Chạy lần đầu bằng PowerShell

1. Clone repository của nhóm (thay URL bên dưới bằng đường dẫn GitHub thật):

   ```powershell
   git clone <URL_REPOSITORY_NHOM> BehaviorVision
   cd BehaviorVision
   ```

2. Cài các thư viện và tạo môi trường Python:

   ```powershell
   .\install_windows.bat
   ```

   Script sử dụng `.venv`, cài `requirements.txt`, rồi tạo `.env` từ `.env.example` nếu chưa có. Nếu script báo chưa tìm thấy Python, kiểm tra `py --list`.

3. Mở `.env`, kiểm tra:

   ```ini
   APP_HOST=127.0.0.1
   APP_PORT=5006
   OLLAMA_URL=http://127.0.0.1:11434
   OLLAMA_MODEL=qwen3.5:4b
   GEMINI_API_KEY=
   ```

   - **Local AI**: cài và mở Ollama, sau đó chạy `ollama pull qwen3.5:4b` **trên máy thành viên**. Không cần Gemini API key để dùng Local AI.
   - **Gemini**: từng thành viên tự đặt `GEMINI_API_KEY` của mình và kiểm tra `GEMINI_MODEL` có được tài khoản đó hỗ trợ hay không.
   - **Không commit `.env` hoặc chia sẻ API key**. `.env.example` chỉ là bản mẫu không chứa thông tin bí mật.

4. Kiểm tra môi trường:

   ```powershell
   .\.venv\Scripts\python.exe check_v10.py
   ```

   Đây là kiểm tra thư viện/trạng thái dịch vụ, không phải kiểm thử chất lượng nhận diện AI.

5. Chạy website:

   ```powershell
   .\run_v11.bat
   ```

   Mở **http://127.0.0.1:5006** trên chính máy đó (trừ khi bạn chỉnh `APP_PORT`).

   Nếu cần, có thể chạy trực tiếp: `.\.venv\Scripts\python.exe app.py`.

6. Khi cần chạy kiểm thử mã nguồn:

   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```

## Ghi chú về bản gốc và kiểm tra

Trong RAR của nhóm, `app.py` sử dụng `video_metric_history.py` nhưng file đó **không có trong RAR**. Gói sạch đã **bổ sung riêng module này** dựa vào API và bài kiểm thử có sẵn trong chính RAR để trang xem lịch sử hiệu năng có thể hoạt động. Đây là thay đổi chức năng duy nhất nhằm sửa phần thiếu của gói gốc; các file Python/JavaScript khác vẫn giữ nguyên nội dung.

Đã chạy bộ kiểm thử tự động trên bản sạch: **179 đạt, 19 bỏ qua**. Một số kiểm thử tích hợp bị bỏ qua do giới hạn môi trường, nên vẫn cần chạy thử Gemini/Ollama/camera trên máy thành viên.

## Thành viên khác cần tải những gì?

**Được lưu trong repository:** file `.py`, `static/`, `templates/`, `tests/`, `requirements.txt`, `install_windows.bat`, `run_v11.bat`, `.env.example`, `.gitignore` và `README.md`.

**Không lưu trên GitHub:** `.venv/`, `.env`, file video/ghi hình trong `uploads/`, cơ sở dữ liệu `*.sqlite3`, cache, log, kết quả thí nghiệm của từng máy và bộ model Ollama. Các tệp dữ liệu này phát sinh riêng sau khi chạy trên máy thành viên.

Thư mục `uploads/` có `.gitkeep` để giữ cấu trúc; video thật phải được tải lên sau khi cài. Nếu cần demo với một bộ video dùng chung, nhóm hãy chia sẻ bộ video qua kênh riêng có quyền sử dụng phù hợp; không đưa dữ liệu riêng tư lên GitHub.

**Lưu ý:** Truy cập web từ máy B vào website đang chạy trên máy A không có nghĩa AI hoặc CPU/GPU sẽ chạy trên B. Việc giám sát và xử lý trên server đo phần cứng của máy A.

## Đóng góp và cập nhật repository

Tạo nhánh riêng thay vì đẩy thẳng hoặc ghi đè `main`:

```powershell
git switch -c cleanup/source-tu-rar-v11-1
git add -A
git diff --cached --name-only
git diff --cached --check
git commit -m "Clean project source and update README"
git push -u origin cleanup/source-tu-rar-v11-1
```

Tạo Pull Request để nhóm rà soát rồi mới merge. Trước khi commit, kiểm tra không có `.env`, `.venv`, video, SQLite. Nếu chúng **từng được commit trước đây**, `.gitignore` không xóa dấu vết khỏi lịch sử Git; cần xử lý riêng, đồng thời thay API key đã lộ.

## Lưu ý bảo mật và giới hạn

- Mặc định chỉ chạy `127.0.0.1`. Không mở ứng dụng công khai trên Internet khi chưa bổ sung xác thực và bảo vệ dữ liệu.
- Không đưa mật khẩu, khóa API, video nhận diện cá nhân hoặc kết quả riêng tư vào commit.
- Các chỉ số GPU có thể không có nếu phần cứng/driver không hỗ trợ; thiếu số liệu không đồng nghĩa GPU bằng 0.
- Ứng dụng không bảo đảm nhận diện chính xác mọi hành động; nên kiểm thử video thực tế trên từng máy trước khi demo.
