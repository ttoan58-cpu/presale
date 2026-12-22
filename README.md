# Presales Sizing

Nền tảng sizing hạ tầng cho đội presales. Bản này gồm khung nền tảng (tài khoản, vai trò, dự án, phương án, yêu cầu, nhật ký) và phần sizing cụm server ảo hoá có diễn giải, lưu lịch sử và xuất Excel.

| Thư mục | Nội dung |
| --- | --- |
| `backend/` | FastAPI, SQLAlchemy, Alembic. Công thức nằm trong `app/modules/`, không phụ thuộc giao diện hay cơ sở dữ liệu |
| `frontend/` | Next.js, TypeScript |
| `docker/`, `docker-compose.yml` | Chạy trọn bộ: PostgreSQL, backend, frontend, Nginx |

## Chạy trên máy Windows

1. Cài [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) (bản dành cho Windows, giữ các lựa chọn mặc định), khởi động lại máy nếu được yêu cầu, rồi mở Docker Desktop một lần.
2. [Tải mã nguồn](https://github.com/ttoan58-cpu/presale/archive/refs/heads/main.zip) và giải nén.
3. Bấm đúp `start-windows.cmd` trong thư mục vừa giải nén. Lần đầu, file này hỏi email, tên và mật khẩu cho tài khoản quản trị, rồi tự mở trình duyệt.

Lần sau chỉ cần mở Docker Desktop rồi vào lại địa chỉ cũ. Để cập nhật, tải bản mới, giải nén và bấm đúp lại; dữ liệu được giữ nguyên trong Docker. Mật khẩu cơ sở dữ liệu nằm ở `%LOCALAPPDATA%\Presales\settings.env`, đừng xoá file này.

Quên mật khẩu đăng nhập: mở PowerShell và chạy

```powershell
docker exec -it presales-backend-1 python -m app.cli set-password ban@congty.vn
```

## Chạy bằng Docker trên máy chủ

```sh
cp .env.example .env        # rồi điền POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec backend python -m app.cli create-admin ban@congty.vn "Tên của bạn"
```

Mở http://localhost:8080 và đăng nhập. Quản trị viên tạo thêm tài khoản ở mục Tài khoản.

Khi đặt lên máy chủ, cần HTTPS ở phía trước (ví dụ Nginx hoặc Caddy của công ty), vì cookie đăng nhập chỉ gửi qua HTTPS. Sao lưu dữ liệu:

```sh
docker compose exec -T db pg_dump -U presales -Fc presales > presales.dump
```

## Phát triển

Cần Python 3.12 trở lên, Node 22 và PostgreSQL 16.

```sh
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
export PRESALES_DATABASE_URL=postgresql+psycopg://presales:presales@localhost:5432/presales
export PRESALES_COOKIE_SECURE=false
alembic upgrade head
uvicorn app.main:app --reload
```

```sh
cd frontend
npm ci
npm run dev                 # http://localhost:3000, chuyển /api sang cổng 8000
```

Tài liệu API: http://localhost:8000/api/docs

### Test

```sh
cd backend
export PRESALES_TEST_DATABASE_URL=postgresql+psycopg://presales:presales@localhost:5432/presales_test
pytest && ruff check .
cd ../frontend && npm run typecheck && npm run build
```

Cơ sở dữ liệu test bị xoá trắng mỗi lần chạy. Không đặt biến này thì chỉ các test công thức chạy.

## Đổi công thức

Phiên bản đã phát hành không được sửa. Backend từ chối khởi động nếu mã của một phiên bản cũ thay đổi, để kết quả đã gửi khách luôn tính lại được.

1. Chép `app/modules/server/virtualization_v1_0_0.py` thành file mới, đổi `VERSION` và sửa cách tính.
2. Đăng ký phiên bản mới ở cuối `app/modules/__init__.py`.
3. Trỏ `app/api/sizing.py` và `app/reporting/server_xlsx.py` sang `DEFAULTS`, `ServerInput` của phiên bản mới.
4. Thêm test với kết quả tính tay.

## Giới hạn hiện tại

- Chưa tính GPU, VDI, Kubernetes, khe PCIe, và chưa mô phỏng việc xếp từng máy ảo lên server.
- Các ngưỡng 80% tải, phần dành cho hypervisor và RAM phụ trội là ước lượng, luôn hiện là giả định trong kết quả.
- Chưa nhập được yêu cầu từ Excel.
