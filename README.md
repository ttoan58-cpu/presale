# Presales Sizing

Nền tảng sizing hạ tầng cho đội presales. Bản này gồm khung nền tảng (tài khoản, vai trò, dự án, phương án, yêu cầu, nhật ký) và phần lập hồ sơ sizing.

Một hồ sơ sizing đi từ danh sách máy (nhập tay, dán từ Excel hoặc tải file Excel đã có), cấp độ an toàn thông tin và lưu lượng giờ cao điểm, rồi ra hai phương án:

- **Cloud**: tổng hợp tài nguyên, đường truyền, tường lửa, dịch vụ ATTT, sao lưu, danh mục để lấy báo giá.
- **On-prem**: quy đổi sang server và storage, danh mục thiết bị gồm cả module quang, dây nhảy, license, bảng đấu nối, tủ rack, công suất, câu hỏi cho khách hàng.

Mỗi phương án xuất được một file Excel có công thức sống và một file draw.io. Yêu cầu cấp độ 1 đến 3 lấy theo Nghị định 331/2026/NĐ-CP và TCVN 14423:2026, cấp độ 4 và 5 chưa đối chiếu đủ.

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

Cơ sở dữ liệu test bị xoá trắng mỗi lần chạy. Không đặt biến này thì chỉ các test công thức và file Excel chạy. Test so công thức Excel với kết quả của backend cần LibreOffice, không có thì được bỏ qua.

## Đổi công thức

Phiên bản đã phát hành không được sửa. Backend từ chối khởi động nếu mã của một phiên bản cũ thay đổi, để kết quả đã gửi khách luôn tính lại được.

1. Chép `app/modules/server/virtualization_v1_0_0.py` (cụm server) hoặc thư mục `app/modules/dossier/v1_0_0/` (hồ sơ sizing) thành bản mới, đổi `VERSION` và sửa cách tính.
2. Đăng ký phiên bản mới ở cuối `app/modules/__init__.py`.
3. Trỏ `app/api/sizing.py` và phần xuất file trong `app/reporting/` sang phiên bản mới.
4. Thêm test với kết quả tính tay.

## Giới hạn hiện tại

- Chưa tính VDI, khe PCIe, và chưa mô phỏng việc xếp từng máy ảo lên server.
- Các ngưỡng 80% tải, phần dành cho hypervisor và RAM phụ trội là ước lượng, luôn hiện là giả định trong kết quả.
- Danh mục on-prem ghi yêu cầu tối thiểu, chưa chọn hãng và chưa có giá.
