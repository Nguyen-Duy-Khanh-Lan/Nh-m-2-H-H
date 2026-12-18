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
- Nếu muốn dùng **Local AI**: cài Ollama và tải `qwen3.5:4b`.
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

   Trước khi kiểm tra dịch vụ, có thể chạy kiểm tra các module Python, template và CSS/JS được tham chiếu:

   ```powershell
   .\.venv\Scripts\python.exe check_source.py
   ```

   Hai tệp `install_windows.bat` và `run_v11.bat` tự chạy kiểm tra mã nguồn này. Nếu thiếu tệp, cần khôi phục tệp được báo từ bản ZIP đầy đủ hoặc GitHub. Kiểm tra không gọi AI, không mở camera và không thay đổi cơ sở dữ liệu.

5. Chạy website:

   ```powershell
   .\run_v11.bat
   ```

   Mở **http://127.0.0.1:5006** trên chính máy đó (trừ khi bạn chỉnh `APP_PORT`).

   Nếu cần, có thể chạy trực tiếp: `.\.venv\Scripts\python.exe app.py`.

6. Khi cần chạy kiểm thử mã nguồn:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install pytest
   .\.venv\Scripts\python.exe -m pytest -q
   ```

## Ghi chú về bản gốc và kiểm tra

- Khôi phục `video_service.py` từ bản V11.1 OnDinh Full. Module cung cấp `probe_video()` để đọc thuộc tính video khi tải lên. Bản ZIP GitHub Clean trước đây thiếu tệp này nên Flask không thể khởi động.
- Giữ nguyên module `video_metric_history.py` đã bổ sung ở bản GitHub Clean để hỗ trợ lịch sử hiệu năng.
- Bổ sung `check_source.py` và kiểm thử phát hiện tệp nguồn bị thiếu. Điều chỉnh bài kiểm thử Flask để chờ worker ghi xong số liệu trước khi thử xóa phiên. Không thay đổi các tính năng phân tích AI, thiết kế giao diện hay cơ chế điều phối.
- Đã kiểm tra bản đóng gói theo danh sách tệp Git: 200 kiểm thử đạt và 9 kiểm tra con đạt trong môi trường Linux/Python 3.12 có đầy đủ thư viện. Khởi động Flask tại cổng 5006, truy cập 5 trang chính và tải video thử đều thành công. Máy Windows cần kiểm tra camera, Gemini và Ollama thật theo cấu hình riêng. Bộ kiểm thử không xác nhận chất lượng suy luận thực tế.

## Lưu ý bảo mật và giới hạn

- Mặc định chỉ chạy `127.0.0.1`. Không mở ứng dụng công khai trên Internet khi chưa bổ sung xác thực và bảo vệ dữ liệu.
- Không đưa mật khẩu, khóa API, video nhận diện cá nhân hoặc kết quả riêng tư vào commit.
- Các chỉ số GPU có thể không có nếu phần cứng/driver không hỗ trợ; thiếu số liệu không đồng nghĩa GPU bằng 0.
- Ứng dụng không bảo đảm nhận diện chính xác mọi hành động; nên kiểm thử video thực tế trên từng máy trước khi demo.
