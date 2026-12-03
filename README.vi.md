# VideoLab 0.1

Bộ công cụ xử lý video với giao diện web hiện đại, xử lý nền có tiến trình và hủy tác vụ. VideoLab dùng **Python + Flask + FFmpeg/FFprobe + OpenCV + yt-dlp**. Ở chế độ **local**, video được xử lý trên máy bạn; khi triển khai thành **web service** (Docker/Render), video bạn upload được gửi lên máy chủ hosting để xử lý.

> Chỉ sử dụng VideoLab với nội dung bạn sở hữu hoặc có quyền xử lý. VideoLab không vượt qua DRM và không tải nội dung trả phí trái phép.

---

## Tính năng

| Công cụ | Chức năng |
| --- | --- |
| **Dashboard** | Tổng quan tác vụ, trạng thái FFmpeg/OpenCV, dung lượng ổ đĩa, đầu ra gần đây |
| **Video Downloader** | Phân tích URL bằng yt-dlp, chỉ xuất **MP4** (video) hoặc **MP3** (audio), chọn mức chất lượng có sẵn |
| **Video Converter** | Chuyển MP4/MKV/MOV/AVI/WebM, đổi độ phân giải, FPS, bitrate, CRF, preset; chuyển hàng loạt tối đa 20 tệp |
| **Video Compressor** | Nén theo 4 mức CRF, tùy chỉnh CRF, hạ độ phân giải, so sánh dung lượng trước/sau |
| **Video Cutter** | Chọn mốc bằng timeline/ô thời gian, cắt chính xác (mã hóa lại) hoặc nhanh (stream copy), giữ âm thanh |
| **Subtitle Remover** | Xóa track phụ đề rời bằng FFmpeg; xóa phụ đề gắn cứng bằng OpenCV Inpainting + Optical Flow |
| **Text Remover** | Chọn nhiều vùng chữ/logo/watermark, xem trước từng khung hình, xóa bằng Telea/Navier-Stokes, giữ âm thanh |
| **Subtitle Extractor** | Trích track phụ đề sang SRT/ASS/VTT; nhiều track được đóng gói ZIP |
| **Video Information** | Đọc container, codec, độ phân giải, FPS, bitrate, track audio/subtitle, rotation, chapter bằng FFprobe |
| **Settings** | Kiểm tra FFmpeg/FFprobe/OpenCV/yt-dlp, resource mode, số worker, CRF/preset/audio mặc định, dọn temp, mở thư mục |

### Điểm nổi bật

- **Tác vụ nền** dùng `ThreadPoolExecutor`, có tiến trình %, thông điệp trạng thái, hủy tác vụ (kể cả tiến trình FFmpeg con).
- **Upload kéo thả**, nhiều tệp, lưu cục bộ với token ngẫu nhiên; tên gốc được lưu trong sidecar JSON.
- **Xem trước video** trực tiếp trong trình duyệt; Text Remover có preview trước/sau khi inpaint.
- **Chọn vùng bằng chuột** trên canvas overlay, hỗ trợ nhiều vùng, hoàn tác, xóa vùng.
- **Giao diện tối**, sidebar cố định, accent tím/cyan, responsive, toast thông báo, activity panel.
- **Không có nút giả**: mọi nút đều gọi API/FFmpeg/OpenCV thật.

---

## Yêu cầu

- Windows 10/11 (64-bit)
- Python **3.10+** (khuyến nghị 3.11+; yt-dlp 2026.11.23 yêu cầu 3.11+, Python 3.10 dùng bản tương thích mới nhất 2026.10.21)
- FFmpeg + FFprobe có `libx264`, `libvpx-vp9`, `libopus`, `aac`, `libmp3lame`
- Khoảng 1–2 GB dung lượng trống cho FFmpeg và video tạm

VideoLab đã được kiểm thử với:

- Python 3.10+ (khuyến nghị 3.11+)
- Flask 3.1.3
- OpenCV 5.1.0
- NumPy 2.2.6
- yt-dlp stable 2026.11.23 trên Python 3.11+ hoặc 2026.10.21 trên Python 3.10 (cài qua `yt-dlp[default]`) + Deno >=2.3 cho YouTube
- FFmpeg 9.1 essentials (gyan.dev)

---

## Cài đặt nhanh

1. Cài Python từ <https://www.python.org/downloads/windows/> và tick **Add python.exe to PATH**.
2. Đặt FFmpeg vào một trong các vị trí sau:
   - `tools\ffmpeg\bin\ffmpeg.exe` và `tools\ffmpeg\bin\ffprobe.exe`, hoặc
   - thư mục bất kỳ trong `tools\ffmpeg*\bin`, hoặc
   - cấu hình đường dẫn trong **Settings → Thư mục FFmpeg**, hoặc
   - cài FFmpeg vào `PATH`.
3. Nhấp đúp **`start.bat`**.

`start.bat` sẽ:

- tạo `.venv` nếu chưa có;
- cài dependencies từ `requirements.txt`;
- kiểm tra FFmpeg;
- chạy server tại <http://127.0.0.1:5000> và tự mở trình duyệt.

### Chạy thủ công

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

Để tắt tự mở trình duyệt:

```bat
set VIDEOLAB_NO_BROWSER=1
.venv\Scripts\python.exe app.py
```

Đổi cổng tạm thời:

```bat
set VIDEOLAB_PORT=5050
.venv\Scripts\python.exe app.py
```

---

## Cấu trúc dự án

```
VideoLab 0.1/
├── app.py                     # Flask app + toàn bộ route/API
├── config.py                  # đường dẫn, settings, tìm FFmpeg
├── requirements.txt
├── start.bat
├── backend/
│   ├── task_manager.py        # hàng đợi, tiến trình, hủy tác vụ
│   ├── ffmpeg_utils.py        # probe, chạy FFmpeg, parse progress
│   ├── video_info.py          # đọc thông tin media
│   ├── downloader.py          # yt-dlp analyze/download
│   ├── converter.py
│   ├── compressor.py
│   ├── cutter.py
│   ├── inpaint_engine.py      # OpenCV inpainting + optical flow
│   ├── text_remover.py
│   ├── subtitle_remover.py
│   └── subtitle_extractor.py
├── templates/                 # Jinja2: base, dashboard, từng công cụ
├── static/
│   ├── css/main.css
│   ├── js/                    # common.js + JS từng trang
│   └── assets/                # icons.svg, favicon.svg
├── uploads/                   # video đã upload (token)
├── outputs/                   # tệp kết quả
├── temp/                      # tệp tạm, dọn theo Settings
├── tools/ffmpeg/              # FFmpeg (không commit)
├── tests/test_videolab.py     # smoke test end-to-end
└── cookies.txt                # tùy chọn cho downloader
```

---

## Sử dụng

### Downloader

1. Dán URL video công khai.
2. Bấm **Phân tích** để xem tiêu đề, thời lượng, thumbnail, danh sách định dạng.
3. Chọn định dạng (hoặc chỉ audio) rồi bấm **Tải xuống**.
4. Tệp nằm trong `outputs/`, có thể xem/tải ngay trên giao diện.

Nếu nguồn yêu cầu đăng nhập/chống bot, đặt `cookies.txt` định dạng Netscape vào thư mục gốc dự án. VideoLab không hỗ trợ vượt DRM, livestream hoặc nội dung riêng tư.

### Converter

1. Kéo thả một hoặc nhiều video.
2. Chọn định dạng, độ phân giải, FPS, bitrate (để trống dùng CRF), preset, chế độ audio.
3. Bấm **Bắt đầu chuyển đổi**. Mỗi tệp là một tác vụ riêng.

Lưu ý: chuyển sang WebM (VP9) chậm hơn đáng kể. Phụ đề dạng track không được sao chép sang tệp mới.

### Compressor

Chọn mức nén (CRF 23/27/31/34) hoặc bật CRF tùy chỉnh, có thể hạ độ phân giải. Kết quả hiển thị dung lượng trước/sau và % tiết kiệm.

### Cutter

- Kéo timeline hoặc nhập `HH:MM:SS` / số giây.
- Nút **Lấy mốc** lấy thời điểm đang phát.
- **Chính xác** mã hóa lại để cắt đúng khung hình; **Nhanh (copy)** giữ nguyên chất lượng nhưng cắt tại keyframe gần nhất.

### Text Remover

1. Tải video.
2. Kéo chuột trên video để tạo vùng chữ; có thể tạo nhiều vùng.
3. Chọn thuật toán (Telea/Navier-Stokes), độ giãn mask, bán kính inpaint, temporal consistency.
4. Bấm **Xem trước khung hình** để so sánh trước/sau.
5. Chọn khoảng thời gian (hoặc toàn bộ video) rồi bấm **Xóa chữ & xuất video**.

VideoLab xử lý từng khung hình bằng inpainting, không phủ hình chữ nhật đen. Optical Flow giúp mask bám theo chuyển động và giảm nhấp nháy. Âm thanh gốc được giữ lại (AAC 192 kbps). Đây là **phục hồi ước lượng**: nền phức tạp, chuyển động nhanh hoặc vùng chọn quá rộng có thể để lại vết mờ; không cam kết xóa hoàn hảo. Không dùng mô hình AI lớn.

### Subtitle Remover

- **Track phụ đề:** chọn track cần xóa, remux sang MKV/MP4, không mã hóa lại video.
- **Phụ đề gắn cứng:** chọn vùng chứa phụ đề, chọn khoảng thời gian, dùng inpainting tương tự Text Remover. Có preview trước khi xuất và giữ âm thanh; chất lượng phụ thuộc vào nền phía sau chữ, không đảm bảo hoàn hảo. Phụ đề dạng hình ảnh (PGS/DVD) chỉ có thể xóa, không OCR sang văn bản.

### Subtitle Extractor

Chọn track văn bản, chọn SRT/ASS/VTT, bấm trích xuất. Track dạng hình ảnh (PGS/DVD) không chuyển được sang định dạng văn bản; dùng Subtitle Remover thay thế.

### Video Information

Tải video lên để xem toàn bộ thông số kỹ thuật. Nút **Sao chép tóm tắt** sao chép nhanh thông tin chính.

### Settings

- Kiểm tra phiên bản FFmpeg/FFprobe/OpenCV/yt-dlp.
- Đổi số worker, CRF/preset/audio mặc định, giờ dọn temp.
- Mở nhanh thư mục uploads/outputs/temp.
- Cổng máy chủ được đặt qua biến môi trường (`PORT` trên Render, `VIDEOLAB_PORT` khi chạy local).

---

## API chính

Tất cả API trả JSON, lỗi có dạng `{"error": "..."}`.

| Method | Endpoint | Mô tả |
| --- | --- | --- |
| `POST` | `/api/upload` | Upload nhiều file, field `files` |
| `GET` | `/api/files/upload/<token>` | Xem file đã upload |
| `GET` | `/api/files/output/<name>` | Xem/tải file kết quả (`?download=1`) |
| `POST` | `/api/downloader/analyze` | Phân tích URL |
| `POST` | `/api/downloader/download` | Tạo tác vụ tải |
| `POST` | `/api/converter/convert` | Tạo tác vụ chuyển đổi (1 hoặc nhiều token) |
| `POST` | `/api/compressor/compress` | Tạo tác vụ nén |
| `POST` | `/api/cutter/cut` | Tạo tác vụ cắt |
| `POST` | `/api/subtitle-remover/remove-tracks` | Xóa track phụ đề |
| `POST` | `/api/subtitle-remover/remove-hardsub` | Xóa phụ đề gắn cứng |
| `POST` | `/api/subtitle-extractor/extract` | Trích xuất phụ đề |
| `POST` | `/api/text-remover/preview` | Trả 2 ảnh JPEG base64 trước/sau |
| `POST` | `/api/text-remover/process` | Tạo tác vụ xóa chữ |
| `GET` | `/api/tasks` | Danh sách tác vụ (`?kind=`, `?limit=`, `?active=1`) |
| `GET` | `/api/tasks/<id>` | Chi tiết tác vụ |
| `POST` | `/api/tasks/<id>/cancel` | Hủy tác vụ |
| `DELETE` | `/api/tasks/<id>` | Xóa tác vụ đã kết thúc |
| `GET` | `/api/status` | Trạng thái công cụ, dung lượng, settings |
| `GET/POST` | `/api/settings` | Đọc/lưu settings |
| `POST` | `/api/system/open-folder` | Mở thư mục (`uploads`/`outputs`/`temp`/`base`) |
| `POST` | `/api/system/cleanup` | Dọn temp/uploads cũ |

Tác vụ có trạng thái `queued`, `running`, `completed`, `failed`, `cancelled`; trường `progress` từ 0–100 và `result.outputs` chứa file kết quả.

---

## Kiểm thử

Bộ test tự sinh video bằng FFmpeg (testsrc + sine + drawtext) và kiểm tra:

- đọc thông tin video và track phụ đề;
- convert MP4 → MKV/WebM, đổi độ phân giải/FPS;
- nén, cắt, giữ âm thanh;
- xóa track phụ đề, trích xuất SRT/ASS/VTT;
- preview và xuất video Text Remover (kiểm tra pixel, âm thanh, thời lượng);
- downloader qua HTTP server nội bộ;
- hủy tác vụ đang chạy;
- API upload/convert/preview và settings.

Chạy:

```bat
.venv\Scripts\python.exe -m unittest tests.test_videolab -v
```

Test tự dọn file trong `outputs/` do nó tạo ra và thư mục `temp/test_run/`.

---

## Giới hạn & lưu ý

- **Xóa chữ/phụ đề gắn cứng là phục hồi ước lượng**, không thể hoàn hảo. Nền phức tạp, chuyển động nhanh, chữ che chi tiết lớn hoặc vùng chọn quá rộng sẽ để lại vết mờ.
- **Phụ đề dạng hình ảnh** (PGS, DVD) không trích xuất được sang SRT/ASS/VTT; VideoLab không tích hợp OCR.
- **DRM, livestream, nội dung riêng tư** không được hỗ trợ. Không có cơ chế vượt bảo vệ bản quyền.
- **WebM/VP9** mã hóa chậm; video 4K dài có thể mất nhiều thời gian.
- **Upload giới hạn 12 GB** mỗi request (chỉnh trong **Settings → Giới hạn tải lên**, tối đa 12 GB; trên Render Free bị chặn ở 100 MB bởi `VIDEOLAB_MAX_UPLOAD_MB`). Dung lượng RAM/ổ đĩa và tốc độ ổ đĩa ảnh hưởng trực tiếp.
- **Tệp upload/output không tự xóa** để tránh mất dữ liệu; dùng Settings để dọn temp/uploads cũ.
- **Chạy cục bộ**: server chỉ lắng nghe `127.0.0.1`, không mở ra mạng LAN.
- Nếu FFmpeg báo thiếu encoder, thay bản build có đủ `libx264`, `libvpx-vp9`, `libopus`, `aac`, `libmp3lame`.

---

## Xử lý sự cố

| Triệu chứng | Cách khắc phục |
| --- | --- |
| “Không tìm thấy FFmpeg” | Đặt `ffmpeg.exe`/`ffprobe.exe` vào `tools\ffmpeg\bin`, hoặc cấu hình **Settings → Thư mục FFmpeg**, hoặc thêm FFmpeg vào PATH |
| `start.bat` báo thiếu Python | Cài Python 3.10+ (khuyến nghị 3.11+) và tick “Add python.exe to PATH” |
| Cài pip thất bại | Kiểm tra mạng, chạy `.venv\Scripts\python.exe -m pip install -r requirements.txt` |
| Video không phát trong trình duyệt | Trình duyệt không hỗ trợ codec (ví dụ MKV/AVI); tải file về hoặc chuyển sang MP4 |
| Upload lỗi 413 | Video vượt giới hạn trong **Settings → Giới hạn tải lên** (mặc định/tối đa 12 GB; Render Free 100 MB). Giảm dung lượng video hoặc tăng giới hạn nếu máy đủ tài nguyên |
| Tác vụ treo | Mở Activity panel, hủy tác vụ; kiểm tra ổ đĩa/temp và log console |
| Downloader lỗi 403/bot | Cập nhật yt-dlp, thử lại sau, hoặc dùng `cookies.txt` hợp lệ |
| YouTube báo “không trả player response” | Mở **Settings → Chẩn đoán YouTube** (hoặc `/api/downloader/diagnostics`), xem **Lỗi gần nhất** và bấm **Chẩn đoán sâu** để chạy một lần kiểm tra an toàn. Nếu `youtube_ready` là true mà vẫn lỗi, YouTube đang từ chối IP máy chủ — giới hạn hosting/datacenter, không phải thiếu package. Thử mạng/region khác hoặc cookie hợp lệ qua `VIDEOLAB_COOKIE_FILE` |
| YouTube báo HTTP 429 / “PO Token Providers: none” | Đây là giới hạn tần suất từ IP máy chủ, không phải thiếu package. Chờ 15–30 phút; nếu vẫn lỗi thì IP hosting đã bị chặn. Thử mạng khác hoặc cookie hợp lệ qua `VIDEOLAB_COOKIE_FILE`. Dòng PO Token chỉ là thông tin |
| Xóa chữ còn vết | Tăng “Giãn nở mask”, thử Navier-Stokes, chọn vùng sát chữ hơn, bật temporal consistency |

---

## Giấy phép & thư viện

- **Flask** — BSD-3-Clause
- **Waitress** — ZPL-2.1
- **OpenCV** (`opencv-python-headless`) — Apache-2.0
- **NumPy** — BSD-3-Clause
- **yt-dlp** — Unlicense
- **FFmpeg** — LGPL/GPL tùy bản build; bản essentials của gyan.dev là GPL. Khi phân phối lại, cần tuân thủ giấy phép tương ứng và cung cấp nguồn nếu được yêu cầu.

Mã nguồn VideoLab trong dự án này được cung cấp cho mục đích học tập/cá nhân. Bạn chịu trách nhiệm về bản quyền nội dung mình xử lý.

---

## Cài đặt nhanh (khuyến nghị)

```bat
setup.bat
start.bat
```

- `setup.bat`: kiểm tra Python, tạo `.venv`, cài dependencies từ `requirements.txt`, kiểm tra FFmpeg. **Không cài lại Python, không sửa PATH.**
- `start.bat`: kiểm tra môi trường, đặt `TMP/TEMP` vào `temp/`, khởi động server tại <http://127.0.0.1:5000>. Giữ cửa sổ này mở trong lúc dùng.

## Cấu hình FFmpeg nâng cao

VideoLab tìm FFmpeg theo thứ tự:

1. **Settings → Thư mục FFmpeg** (`ffmpeg_dir` trong `settings.json`).
2. Biến môi trường `FFMPEG_PATH` / `FFPROBE_PATH` — có thể là **đường dẫn thư mục** hoặc **đường dẫn trực tiếp tới file exe**.
3. OS PATH và thư mục `tools/ffmpeg` trong dự án.

Ví dụ:

```bat
set FFMPEG_PATH=D:\ffmpeg\bin\ffmpeg.exe
set FFPROBE_PATH=D:\ffmpeg\bin\ffprobe.exe
start.bat
```

hoặc trên Linux:

```bash
export FFMPEG_PATH=/usr/bin/ffmpeg
export FFPROBE_PATH=/usr/bin/ffprobe
```

Ứng dụng **không crash** nếu thiếu FFmpeg: API/status báo rõ, banner cảnh báo hiển thị trên mọi trang và các tác vụ phụ thuộc FFmpeg trả lỗi dễ hiểu. Các chức năng không cần FFmpeg vẫn dùng được.

## Biến môi trường

Xem `.env.example`. Các biến chính: `VIDEOLAB_SECRET_KEY`, `VIDEOLAB_PORT`, `VIDEOLAB_HOST`, `VIDEOLAB_NO_BROWSER`, `FFMPEG_PATH`, `FFPROBE_PATH`, `VIDEOLAB_ALLOW_LOCALHOST`, `VIDEOLAB_DEBUG`, `VIDEOLAB_COOKIE_FILE`.

- `VIDEOLAB_ALLOW_LOCALHOST=1` **chỉ dùng cho test local**: mặc định Downloader chặn URL trỏ tới localhost/private network để tránh SSRF.
- `VIDEOLAB_DEBUG=1` hiển thị chi tiết lỗi API; log luôn được ghi vào `logs/videolab.log` (xoay vòng 5 MB).
- `VIDEOLAB_COOKIE_FILE` trỏ tới file cookie Netscape tùy chọn (ví dụ Render Secret File tại `/etc/secrets/cookies.txt`). Nội dung cookie không bao giờ được ghi log hoặc trả về qua API; `cookies.txt` trong thư mục dự án vẫn là fallback.

## Chế độ tài nguyên

Trong **Settings**:

| Chế độ | Hành vi |
|---|---|
| `LOW RESOURCE` | 1 task đồng thời, 1 thread FFmpeg — phù hợp máy RAM/CPU hạn chế |
| `BALANCED` | Tối đa 2 task, 2 thread FFmpeg (mặc định) |
| `PERFORMANCE` | Dùng `CPU threads` và `max_workers` do bạn đặt |

Có thể cấu hình thêm: CRF mặc định, preset, bitrate audio, giới hạn upload (MB), thời gian dọn temp, cổng server.

## Ghi chú về các tính năng

- **Downloader**: hiện chỉ xuất MP4 (video) hoặc MP3 (âm thanh); danh sách độ phân giải được lấy từ nguồn. Không có lựa chọn MKV/WebM/M4A/WAV trong Downloader.
- **Converter**: chuyển đổi giữa MP4/MKV/MOV/AVI/WebM và điều chỉnh độ phân giải, FPS, CRF/bitrate theo các tùy chọn đang có trong giao diện.
- **Compressor**: nén video theo các mức chất lượng và tùy chọn codec mà FFmpeg trên máy hỗ trợ.
- **Task History**: theo dõi trạng thái, tiến trình và hủy tác vụ; trên Render, tối đa 10 tác vụ ở trạng thái chờ hoặc đang chạy được tính gộp.
- **YouTube**: cần yt-dlp stable cài qua `yt-dlp[default]` (có `yt-dlp-ejs`) cùng Deno >=2.3 hoặc Node >=22. Nếu thiếu runtime, Downloader sẽ báo hướng dẫn; các công cụ xử lý file vẫn có thể sử dụng.

## Bảo mật

- Mọi lệnh FFmpeg dùng `subprocess` với **danh sách arguments, `shell=False`**, không ghép chuỗi từ input người dùng.
- Chặn path traversal cho upload/output, kiểm tra extension, giới hạn số file và dung lượng request.
- URL tải bị chặn nếu trỏ tới localhost/private IP (trừ khi bật `VIDEOLAB_ALLOW_LOCALHOST`).
- `SECRET_KEY` lấy từ env hoặc sinh ngẫu nhiên khi khởi động; không lưu secret trong repo.
- Security headers: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, CSP cơ bản, `Cache-Control: no-store` cho API.
- Lỗi 500 không trả stack trace khi `VIDEOLAB_DEBUG` không bật; traceback chỉ ghi vào log.

## Chế độ local và cloud

| Chế độ | Video được xử lý ở đâu | File lưu ở đâu |
|---|---|---|
| **Local** (`start.bat` trên Windows) | Trên máy của bạn | `uploads/`, `outputs/`, `temp/` trong dự án |
| **Cloud** (Docker/Render) | Trên máy chủ hosting | Thư mục cục bộ của container |

Khi dùng Render, video bạn upload **được gửi lên máy chủ để xử lý**, không còn là “chạy hoàn toàn trên máy bạn”. Render Free dùng **filesystem tạm thời**: upload/output có thể mất khi restart hoặc redeploy. Không coi Render Free là lưu trữ vĩnh viễn. Các giới hạn thực tế trên Free: 1 worker, 1 tác vụ video đồng thời, upload tối đa 100 MB, tối đa 10 tác vụ chờ hoặc đang chạy (tính gộp).

YouTube Downloader cần **yt-dlp stable** (cài qua `yt-dlp[default]` để có `yt-dlp-ejs`) và **JavaScript runtime** (Deno >=2.3 khuyến nghị; Node >=22 cũng dùng được). Thiếu các thành phần này vẫn không làm crash ứng dụng, nhưng Downloader sẽ hiển thị cảnh báo rõ ràng.

## Triển khai production (Linux / Render)

FFmpeg **không phải thư viện Python** và không nằm trong `requirements.txt`. Trong container/Dockerfile, FFmpeg được cài qua apt. Có sẵn:

- `Dockerfile`: Python 3.11-slim + FFmpeg + Deno 2.9.8 (verify SHA256) + Gunicorn, healthcheck `/health`.
- `render.yaml`: cấu hình Render với health check và env vars.

```bash
docker build -t videolab .
docker run -p 10000:10000 -e VIDEOLAB_SECRET_KEY=... -e VIDEOLAB_ADMIN_USERNAME=admin -e VIDEOLAB_ADMIN_PASSWORD=... videolab
```

Lưu ý: storage mặc định là đĩa cục bộ (`uploads/`, `outputs/`, `temp/`). Với dịch vụ hosting miễn phí, hãy dùng storage adapter/object storage riêng nếu cần lâu dài; VideoLab không tự xóa output của người dùng.

## Kiểm thử

```bat
.venv\Scripts\python.exe -m unittest tests.test_videolab -v
```

Bộ test tự tạo video nhỏ bằng FFmpeg, kiểm tra converter/compressor/cutter/subtitle/text remover/downloader/task cancellation/API/settings. Test downloader bật `VIDEOLAB_ALLOW_LOCALHOST` tạm thời cho HTTP server nội bộ rồi tự tắt.
