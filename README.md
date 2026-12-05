# Pantrify API — Smart Pantry Management

REST API untuk aplikasi Android **Pantrify** (pencatatan stok bahan makanan rumah tangga dengan metode **FEFO — First Expired First Out**). Dibangun dengan **Python FastAPI + MySQL**, autentikasi **JWT (access + refresh token)** dan hash password **bcrypt**.

| | |
|---|---|
| **Repository API** | `0053_API_Pantrify` |
| **Repository Mobile** | [`0053_Pantrify`](https://github.com/Rakha-arch/0053_Pantrify) |
| **Nama / NIM** | Rakha Miftahu Zahran — 20240140053 |
| **Kelas** | A |
| **Mata kuliah** | Project Akhir Pengembangan Aplikasi Mobile 2026 |
| **Universitas** | Universitas Muhammadiyah Yogyakarta |

## Tech stack

| Lapisan | Teknologi |
|---|---|
| Framework | Python 3.11+, FastAPI, Uvicorn |
| Database | MySQL 8 / MariaDB (`mysql-connector-python`, query parameterized) |
| Autentikasi | PyJWT (HS256) access + refresh token dengan rotasi, bcrypt |
| Konfigurasi | python-dotenv (`.env`) |
| Pengujian | pytest, httpx |

## Struktur repositori

```
pantrify-backend/
  app/main.py                 # seluruh endpoint: auth, kategori, produk, inventaris, pengguna
  schema.sql                  # skema acuan (users, refresh_tokens, categories, products, inventory_batches)
  requirements.txt
  start_backend.cmd           # menjalankan server di Windows
  tests/test_api_contract.py  # uji kontrak route
  .env                        # kredensial DB & JWT (tidak di-commit)
```

## Cara menjalankan

```powershell
cd pantrify-backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Isi `.env` lebih dulu:

```ini
PORT=3000
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=root
DB_PASSWORD=isi_password_mysql
DB_NAME=pantrify_db
JWT_SECRET=isi_secret_acak
JWT_REFRESH_SECRET=isi_secret_acak_lain
```

> Port mengikuti server yang dipakai: **3306** untuk XAMPP/MariaDB bawaan, **3307** bila memakai MySQL Server standalone. Kosongkan `DB_PASSWORD` jika root XAMPP tidak diberi password.

Cek server:

```powershell
curl http://localhost:8000/api/health
```

Dokumentasi interaktif: <http://localhost:8000/docs>

## Endpoint

| Method | Endpoint | Akses | Fungsi |
|---|---|---|---|
| POST | `/api/auth/register` | Publik | Registrasi akun |
| POST | `/api/auth/login` | Publik | Login, menerbitkan access + refresh token |
| POST | `/api/auth/refresh` | Refresh token | Token baru (rotasi) |
| POST | `/api/auth/logout` | Refresh token | Mencabut token |
| GET | `/api/auth/me` | Login | Profil pengguna aktif |
| GET/POST/PUT/DELETE | `/api/categories[/{id}]` | Login | CRUDS kategori |
| GET/POST/PUT/DELETE | `/api/products[/{id}]` | Login | CRUDS produk (kategori opsional) |
| GET/POST/PUT/DELETE | `/api/inventory[/{id}]` | Login | CRUDS batch stok |
| POST | `/api/inventory/consume/{product_id}` | Login | Pemakaian stok dengan FEFO |
| GET/PUT/DELETE | `/api/users[/{id}]` | Login | Baca/ubah/hapus pengguna |
| GET | `/api/health` | Publik | Health check |

Semua response memakai envelope `{"status":"success","data":...}`; error memakai HTTP status yang sesuai dengan pesan berbahasa Indonesia. `DELETE /api/users/{id}` boleh dipakai untuk menghapus akun sendiri (fitur **Hapus akun** pada layar Profil); data batch stok dan refresh token ikut terhapus lewat `ON DELETE CASCADE`.

**Data terpisah per akun.** Kolom `user_id` pada `categories`, `products`, dan `inventory_batches` membuat setiap akun hanya melihat dan mengubah datanya sendiri. Akun lain tidak dapat membaca, mengubah, memakai stok, atau menghapus data tersebut (dijawab `404`).

## Skema database

| Entitas | Field utama | Relasi |
|---|---|---|
| `users` | `user_id`, `name`, `email`, `password_hash`, `role`, `created_at` | memiliki `refresh_tokens` |
| `refresh_tokens` | `id`, `user_id`, `token`, `expires_at` | `users.user_id` |
| `categories` | `category_id`, `category_name`, `description` | direferensikan `products` |
| `products` | `product_id`, `category_id` (boleh NULL), `product_name`, `unit`, `min_stock` | `categories`, memiliki `inventory_batches` |
| `inventory_batches` | `batch_id`, `user_id`, `product_id`, `quantity`, `remaining_quantity`, `purchase_date`, `expiry_date`, `status` | `products`, `users` |

## Progress Mingguan (Pertemuan 9–16)

### Pertemuan 9 — 12 November 2026
- `ee9d027` — Initial commit, inisialisasi repositori proyek.
- `db01f8e` — Menyusun README proyek dan rencana fitur.
- `b005b2a` — Refaktor struktur kode backend agar mudah dikembangkan.
- `2fa18c7` — Menggabungkan riwayat awal proyek ke branch `main`.
- `143c2da` — Menyiapkan variabel lingkungan (`.env`) untuk koneksi MySQL dan rahasia JWT.
- `0b9c0e4` — Menyeragamkan konfigurasi koneksi MySQL.
- `0277e24` — Refaktor endpoint utama: pengecekan koneksi database dan struktur respons.

### Pertemuan 10 — 15 November 2026
- `78f423e` — Instalasi backend: dependensi FastAPI, Uvicorn, MySQL connector, PyJWT, bcrypt.

### Pertemuan 11 — 19 s.d. 23 November 2026
- `3931ee3` — Merapikan README setelah perubahan struktur proyek.
- `d8e0a87` — Menambahkan `.gitignore` agar `.env` dan cache Python tidak masuk repositori.
- `ba4c241` — Skema database Pantrify: `users`, `refresh_tokens`, `categories`, `products`, `inventory_batches`.
- `c768e54` — Autentikasi JWT (register, login, refresh dengan rotasi token, logout) dan CRUDS seluruh entitas.
- `b6af334` — Uji kontrak route (`pytest`) dan skrip `start_backend.cmd`.

### Pertemuan 12 — 23 November 2026
- `d98833b` — Dokumentasi README lengkap beserta tangkapan layar aplikasi.

### Pertemuan 13–16 — rencana
- [ ] Penambahan data demo dan penyempurnaan pesan validasi.
- [ ] Pengujian integrasi menyeluruh terhadap MySQL (kasus normal dan kasus tepi).
- [ ] Dokumentasi endpoint akhir dan SRS v2.2.
- [ ] Persiapan demo aplikasi dan bukti pengujian.

> Setiap pertemuan ditambahkan commit baru sesuai pekerjaan yang dilakukan. Riwayat lengkap dapat dilihat dengan `git log --oneline --date=short --pretty="%h %ad %s"`.

## Pengujian

```powershell
python -m pytest tests -q
```

Hasil terakhir: **2 passed** (uji kontrak route). Uji integrasi terhadap MySQL nyata mencakup register/login/refresh/logout, CRUD kategori dan produk, pencarian, batch stok, pemakaian FEFO, batas stok, serta respons 400/401/409/422.
