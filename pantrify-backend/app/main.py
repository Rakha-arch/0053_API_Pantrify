"""Pantrify REST API (FastAPI).

Catatan skema: database MySQL yang dipakai memakai nama kolom warisan
(category_id/category_name, product_id/product_name/min_stock, batch_id/purchase_date).
Seluruh query di bawah memetakan kolom warisan itu ke kontrak API pada SRS
(id, name, minimum_stock, received_at, remaining_quantity) agar Android tidak perlu diubah.
"""

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
import mysql.connector
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field, model_validator

load_dotenv()

SECRET = os.getenv("JWT_SECRET")
if not SECRET:
    raise RuntimeError("JWT_SECRET wajib diatur pada environment")

ACCESS_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "30"))
REFRESH_DAYS = int(os.getenv("REFRESH_TOKEN_DAYS", "30"))

app = FastAPI(title="Pantrify API", version="2.0.0")
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://10.0.2.2:8000").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
def connect():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME"),
    )


def run_sql(statement: str, params: tuple = (), mode: str = "all"):
    """mode: all | one | id | none"""
    conn = connect()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(statement, params)
        if mode == "one":
            result = cursor.fetchone()
        elif mode == "all":
            result = cursor.fetchall()
        elif mode == "id":
            result = cursor.lastrowid
            conn.commit()
        else:
            result = None
            conn.commit()
        return result
    except mysql.connector.Error as exc:
        conn.rollback()
        raise HTTPException(400, "Operasi database gagal") from exc
    finally:
        cursor.close()
        conn.close()


def column_type(table: str, column: str) -> Optional[str]:
    row = run_sql(
        "SELECT DATA_TYPE data_type FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME=%s",
        (table, column),
        mode="one",
    )
    return row["data_type"] if row else None


def ensure_column(table: str, column: str, definition: str) -> None:
    if column_type(table, column) is None:
        run_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}", mode="none")


def widen_column(table: str, column: str, definition: str, expected: str) -> None:
    current = column_type(table, column)
    if current is not None and current != expected:
        run_sql(f"ALTER TABLE {table} MODIFY COLUMN {column} {definition}", mode="none")


def ensure_schema() -> None:
    """Menyelaraskan database warisan ke kebutuhan SRS tanpa menghapus data."""
    run_sql(
        "CREATE TABLE IF NOT EXISTS refresh_tokens ("
        " id INT AUTO_INCREMENT PRIMARY KEY,"
        " user_id INT NOT NULL,"
        " token VARCHAR(100) NOT NULL UNIQUE,"
        " expires_at DATETIME NOT NULL,"
        " created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
        " CONSTRAINT fk_refresh_tokens_user FOREIGN KEY (user_id)"
        " REFERENCES users(user_id) ON DELETE CASCADE)",
        mode="none",
    )
    # FEFO membutuhkan sisa per batch; tipe desimal agar jumlah tidak terpotong.
    ensure_column("inventory_batches", "remaining_quantity", "DECIMAL(12,2) NULL AFTER quantity")
    widen_column("inventory_batches", "quantity", "DECIMAL(12,2) NOT NULL DEFAULT 0", "decimal")
    widen_column("products", "min_stock", "DECIMAL(12,2) NULL DEFAULT 1", "decimal")
    widen_column("inventory_batches", "purchase_date", "DATETIME NOT NULL", "datetime")
    widen_column("inventory_batches", "expiry_date", "DATETIME NOT NULL", "datetime")
    run_sql(
        "UPDATE inventory_batches SET remaining_quantity=quantity "
        "WHERE remaining_quantity IS NULL AND (status IS NULL OR status='active')",
        mode="none",
    )
    # Data terpisah per akun: produk dan kategori diberi pemilik.
    ensure_column("products", "user_id", "INT NULL")
    ensure_column("categories", "user_id", "INT NULL")
    run_sql(
        "UPDATE products SET user_id=(SELECT b.user_id FROM inventory_batches b "
        "WHERE b.product_id=products.product_id ORDER BY b.batch_id LIMIT 1) "
        "WHERE user_id IS NULL",
        mode="none",
    )
    run_sql(
        "UPDATE products SET user_id=(SELECT MIN(user_id) FROM users) WHERE user_id IS NULL",
        mode="none",
    )
    run_sql(
        "UPDATE categories SET user_id=(SELECT p.user_id FROM products p "
        "WHERE p.category_id=categories.category_id AND p.user_id IS NOT NULL LIMIT 1) "
        "WHERE user_id IS NULL",
        mode="none",
    )
    run_sql(
        "UPDATE categories SET user_id=(SELECT p.user_id FROM products p "
        "WHERE p.user_id IS NOT NULL ORDER BY p.product_id LIMIT 1) "
        "WHERE user_id IS NULL",
        mode="none",
    )
    run_sql(
        "UPDATE categories SET user_id=(SELECT MIN(user_id) FROM users) WHERE user_id IS NULL",
        mode="none",
    )


@app.on_event("startup")
def on_startup() -> None:
    try:
        ensure_schema()
    except HTTPException as exc:  # database belum siap: jangan hentikan proses uvicorn
        print(f"[pantrify] peringatan penyelarasan skema: {exc.detail}")


# --------------------------------------------------------------------------- #
# Util
# --------------------------------------------------------------------------- #
def ok(data):
    return {"status": "success", "data": data}


def to_naive(value: datetime) -> datetime:
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def to_api_datetime(value) -> Optional[str]:
    return value.strftime("%Y-%m-%dT%H:%M:%S") if value else None


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
class Register(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)


class Login(BaseModel):
    email: EmailStr
    password: str


class Refresh(BaseModel):
    refresh_token: str


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: Optional[str] = None


class ProductIn(BaseModel):
    category_id: Optional[int] = None
    name: str = Field(min_length=1, max_length=150)
    unit: str = Field(default="pcs", max_length=30)
    minimum_stock: float = Field(default=0, ge=0)


class InventoryIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)
    received_at: datetime
    expiry_date: datetime

    @model_validator(mode="after")
    def normalize_dates(self):
        # Samakan ke waktu lokal tanpa offset agar perbandingan dan penyimpanan MySQL konsisten.
        self.received_at = to_naive(self.received_at)
        self.expiry_date = to_naive(self.expiry_date)
        if self.expiry_date <= self.received_at:
            raise ValueError("Tanggal kedaluwarsa harus setelah tanggal masuk")
        return self


class UserUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=6)


# --------------------------------------------------------------------------- #
# Autentikasi
# --------------------------------------------------------------------------- #
def access_token(user) -> str:
    payload = {
        "type": "access",
        "id": user["id"],
        "email": user["email"],
        "role": user["role"],
        "exp": datetime.now(timezone.utc) + timedelta(minutes=ACCESS_MINUTES),
    }
    return jwt.encode(payload, SECRET, algorithm="HS256")


def issue_tokens(user) -> dict:
    token = str(uuid.uuid4())
    run_sql(
        "INSERT INTO refresh_tokens (user_id, token, expires_at) VALUES (%s,%s,%s)",
        (user["id"], token, datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=REFRESH_DAYS)),
        mode="none",
    )
    return {"access_token": access_token(user), "refresh_token": token, "token_type": "bearer"}


def auth(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Token diperlukan")
    try:
        payload = jwt.decode(authorization[7:], SECRET, algorithms=["HS256"])
        if payload.get("type") != "access":
            raise ValueError
        return payload
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "Access token tidak valid atau kedaluwarsa")


def admin(user=Depends(auth)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Akses admin diperlukan")
    return user


# --------------------------------------------------------------------------- #
# Health & autentikasi
# --------------------------------------------------------------------------- #
@app.get("/")
@app.get("/api/")
@app.get("/api/health")
def health():
    try:
        run_sql("SELECT 1 AS ok", mode="one")
    except mysql.connector.Error:
        raise HTTPException(503, "Gagal terhubung ke database")
    return {"status": "success", "message": "Pantrify FastAPI & MySQL berjalan normal"}


@app.post("/api/auth/register", status_code=201)
def register(body: Register):
    if run_sql("SELECT user_id FROM users WHERE email=%s", (body.email,), mode="one"):
        raise HTTPException(409, "Email sudah terdaftar")
    user_id = run_sql(
        "INSERT INTO users (name,email,password_hash,role) VALUES (%s,%s,%s,'user')",
        (body.name, body.email, bcrypt.hashpw(body.password.encode(), bcrypt.gensalt()).decode()),
        mode="id",
    )
    user = {"id": user_id, "name": body.name, "email": body.email, "role": "user"}
    return ok({"user": user, "tokens": issue_tokens(user)})


@app.post("/api/auth/login")
def login(body: Login):
    row = run_sql(
        "SELECT user_id id,name,email,password_hash,role FROM users WHERE email=%s",
        (body.email,),
        mode="one",
    )
    if not row or not bcrypt.checkpw(body.password.encode(), row["password_hash"].encode()):
        raise HTTPException(401, "Email atau password salah")
    user = {key: row[key] for key in ("id", "name", "email", "role")}
    return ok({"user": user, "tokens": issue_tokens(user)})


@app.post("/api/auth/refresh")
def refresh(body: Refresh):
    row = run_sql(
        "SELECT u.user_id id,u.name,u.email,u.role FROM refresh_tokens t "
        "JOIN users u ON u.user_id=t.user_id WHERE t.token=%s AND t.expires_at>NOW()",
        (body.refresh_token,),
        mode="one",
    )
    if not row:
        raise HTTPException(401, "Refresh token tidak valid")
    run_sql("DELETE FROM refresh_tokens WHERE token=%s", (body.refresh_token,), mode="none")
    return ok({"user": row, "tokens": issue_tokens(row)})


@app.post("/api/auth/logout", status_code=204)
def logout(body: Refresh):
    run_sql("DELETE FROM refresh_tokens WHERE token=%s", (body.refresh_token,), mode="none")


@app.get("/api/auth/me")
def me(user=Depends(auth)):
    row = run_sql(
        "SELECT user_id id,name,email,role,created_at FROM users WHERE user_id=%s",
        (user["id"],),
        mode="one",
    )
    if not row:
        raise HTTPException(404, "Pengguna tidak ditemukan")
    return ok(row)


# --------------------------------------------------------------------------- #
# Kategori
# --------------------------------------------------------------------------- #
CATEGORY_FIELDS = "category_id id, category_name name, description"


def category_by_id(item_id: int, user):
    row = run_sql(
        f"SELECT {CATEGORY_FIELDS} FROM categories WHERE category_id=%s AND user_id=%s",
        (item_id, user["id"]),
        mode="one",
    )
    if not row:
        raise HTTPException(404, "Kategori tidak ditemukan")
    return row


@app.get("/api/categories")
def list_categories(search: Optional[str] = Query(None), user=Depends(auth)):
    pattern = f"%{search}%" if search else "%"
    return ok(
        run_sql(
            f"SELECT {CATEGORY_FIELDS} FROM categories WHERE user_id=%s AND category_name LIKE %s "
            "ORDER BY category_name",
            (user["id"], pattern),
            mode="all",
        )
    )


@app.post("/api/categories", status_code=201)
def create_category(body: CategoryIn, user=Depends(auth)):
    if run_sql(
        "SELECT category_id FROM categories WHERE category_name=%s AND user_id=%s",
        (body.name, user["id"]),
        mode="one",
    ):
        raise HTTPException(409, "Nama kategori sudah dipakai")
    item_id = run_sql(
        "INSERT INTO categories (category_name,description,user_id) VALUES (%s,%s,%s)",
        (body.name, body.description, user["id"]),
        mode="id",
    )
    return ok(category_by_id(item_id, user))


@app.put("/api/categories/{item_id}")
def update_category(item_id: int, body: CategoryIn, user=Depends(auth)):
    category_by_id(item_id, user)
    run_sql(
        "UPDATE categories SET category_name=%s, description=%s "
        "WHERE category_id=%s AND user_id=%s",
        (body.name, body.description, item_id, user["id"]),
        mode="none",
    )
    return ok(category_by_id(item_id, user))


@app.delete("/api/categories/{item_id}", status_code=204)
def delete_category(item_id: int, user=Depends(auth)):
    category_by_id(item_id, user)
    try:
        run_sql(
            "DELETE FROM categories WHERE category_id=%s AND user_id=%s",
            (item_id, user["id"]),
            mode="none",
        )
    except HTTPException:
        raise HTTPException(400, "Kategori masih dipakai oleh produk")


# --------------------------------------------------------------------------- #
# Produk
# --------------------------------------------------------------------------- #
PRODUCT_SELECT = (
    "SELECT p.product_id id, p.category_id, p.product_name name, p.unit, "
    "p.min_stock minimum_stock, c.category_name "
    "FROM products p LEFT JOIN categories c ON c.category_id=p.category_id"
)


def product_by_id(item_id: int, user):
    row = run_sql(
        f"{PRODUCT_SELECT} WHERE p.product_id=%s AND p.user_id=%s",
        (item_id, user["id"]),
        mode="one",
    )
    if not row:
        raise HTTPException(404, "Produk tidak ditemukan")
    return row


def ensure_category(category_id: int, user) -> None:
    if not run_sql(
        "SELECT category_id FROM categories WHERE category_id=%s AND user_id=%s",
        (category_id, user["id"]),
        mode="one",
    ):
        raise HTTPException(400, "Kategori tidak ditemukan")


@app.get("/api/products")
def list_products(search: Optional[str] = Query(None), user=Depends(auth)):
    pattern = f"%{search}%" if search else "%"
    return ok(
        run_sql(
            f"{PRODUCT_SELECT} WHERE p.user_id=%s AND "
            "(p.product_name LIKE %s OR c.category_name LIKE %s) "
            "ORDER BY p.product_name",
            (user["id"], pattern, pattern),
            mode="all",
        )
    )


@app.post("/api/products", status_code=201)
def create_product(body: ProductIn, user=Depends(auth)):
    if body.category_id is not None:
        ensure_category(body.category_id, user)
    item_id = run_sql(
        "INSERT INTO products (category_id,product_name,unit,min_stock,user_id) "
        "VALUES (%s,%s,%s,%s,%s)",
        (body.category_id, body.name, body.unit, body.minimum_stock, user["id"]),
        mode="id",
    )
    return ok(product_by_id(item_id, user))


@app.put("/api/products/{item_id}")
def update_product(item_id: int, body: ProductIn, user=Depends(auth)):
    product_by_id(item_id, user)
    if body.category_id is not None:
        ensure_category(body.category_id, user)
    run_sql(
        "UPDATE products SET category_id=%s, product_name=%s, unit=%s, min_stock=%s "
        "WHERE product_id=%s AND user_id=%s",
        (body.category_id, body.name, body.unit, body.minimum_stock, item_id, user["id"]),
        mode="none",
    )
    return ok(product_by_id(item_id, user))


@app.delete("/api/products/{item_id}", status_code=204)
def delete_product(item_id: int, user=Depends(auth)):
    product_by_id(item_id, user)
    run_sql(
        "DELETE FROM products WHERE product_id=%s AND user_id=%s",
        (item_id, user["id"]),
        mode="none",
    )


# --------------------------------------------------------------------------- #
# Inventaris (batch, FEFO)
# --------------------------------------------------------------------------- #
INVENTORY_SELECT = (
    "SELECT b.batch_id id, b.product_id, p.product_name, b.quantity, "
    "COALESCE(b.remaining_quantity, CASE WHEN b.status='consumed' THEN 0 ELSE b.quantity END) "
    "AS remaining_quantity, b.purchase_date received_at, b.expiry_date, b.status, b.user_id "
    "FROM inventory_batches b JOIN products p ON p.product_id=b.product_id"
)


def inventory_scope(user) -> tuple:
    """Setiap akun hanya melihat batch stok miliknya sendiri."""
    return (" AND b.user_id=%s", (user["id"],))


def inventory_by_id(item_id: int, user):
    row = run_sql(
        f"{INVENTORY_SELECT} WHERE b.batch_id=%s AND b.user_id=%s",
        (item_id, user["id"]),
        mode="one",
    )
    if not row:
        raise HTTPException(404, "Batch inventaris tidak ditemukan")
    return row


def serialize_batch(row):
    data = dict(row)
    data.pop("user_id", None)
    data["received_at"] = to_api_datetime(data["received_at"])
    data["expiry_date"] = to_api_datetime(data["expiry_date"])
    return data


@app.get("/api/inventory")
def list_inventory(search: Optional[str] = Query(None), user=Depends(auth)):
    pattern = f"%{search}%" if search else "%"
    scope, scope_params = inventory_scope(user)
    rows = run_sql(
        f"{INVENTORY_SELECT} WHERE p.product_name LIKE %s{scope} "
        "ORDER BY b.expiry_date, b.purchase_date, b.batch_id",
        (pattern,) + scope_params,
        mode="all",
    )
    return ok([serialize_batch(row) for row in rows])


@app.post("/api/inventory", status_code=201)
def create_inventory(body: InventoryIn, user=Depends(auth)):
    if not run_sql(
        "SELECT product_id FROM products WHERE product_id=%s AND user_id=%s",
        (body.product_id, user["id"]),
        mode="one",
    ):
        raise HTTPException(400, "Produk tidak ditemukan")
    item_id = run_sql(
        "INSERT INTO inventory_batches "
        "(user_id,product_id,quantity,remaining_quantity,purchase_date,expiry_date,status) "
        "VALUES (%s,%s,%s,%s,%s,%s,'active')",
        (
            user["id"],
            body.product_id,
            body.quantity,
            body.quantity,
            to_naive(body.received_at),
            to_naive(body.expiry_date),
        ),
        mode="id",
    )
    return ok(serialize_batch(inventory_by_id(item_id, user)))


@app.put("/api/inventory/{item_id}")
def update_inventory(item_id: int, body: InventoryIn, user=Depends(auth)):
    existing = inventory_by_id(item_id, user)
    if not run_sql(
        "SELECT product_id FROM products WHERE product_id=%s AND user_id=%s",
        (body.product_id, user["id"]),
        mode="one",
    ):
        raise HTTPException(400, "Produk tidak ditemukan")
    # Edit batch mengembalikan sisa ke jumlah penuh bila batch masih aktif.
    remaining = body.quantity if existing["status"] in (None, "active") else 0
    run_sql(
        "UPDATE inventory_batches SET product_id=%s, quantity=%s, remaining_quantity=%s, "
        "purchase_date=%s, expiry_date=%s WHERE batch_id=%s",
        (
            body.product_id,
            body.quantity,
            remaining,
            to_naive(body.received_at),
            to_naive(body.expiry_date),
            item_id,
        ),
        mode="none",
    )
    return ok(serialize_batch(inventory_by_id(item_id, user)))


@app.delete("/api/inventory/{item_id}", status_code=204)
def delete_inventory(item_id: int, user=Depends(auth)):
    inventory_by_id(item_id, user)
    run_sql("DELETE FROM inventory_batches WHERE batch_id=%s", (item_id,), mode="none")


@app.post("/api/inventory/consume/{product_id}")
def consume(product_id: int, quantity: float = Query(..., gt=0), user=Depends(auth)):
    if not run_sql(
        "SELECT product_id FROM products WHERE product_id=%s AND user_id=%s",
        (product_id, user["id"]),
        mode="one",
    ):
        raise HTTPException(404, "Produk tidak ditemukan")
    scope, scope_params = inventory_scope(user)
    batches = run_sql(
        "SELECT batch_id id, quantity, COALESCE(remaining_quantity,quantity) remaining "
        "FROM inventory_batches b WHERE b.product_id=%s AND b.status='active' "
        "AND COALESCE(b.remaining_quantity,quantity)>0"
        f"{scope} ORDER BY b.expiry_date, b.purchase_date, b.batch_id",
        (product_id,) + scope_params,
        mode="all",
    )
    available = sum(float(batch["remaining"]) for batch in batches)
    if available < quantity:
        raise HTTPException(400, f"Stok tidak mencukupi (tersedia {available:g})")
    remaining = quantity
    for batch in batches:
        if remaining <= 0:
            break
        used = min(float(batch["remaining"]), remaining)
        left = float(batch["remaining"]) - used
        run_sql(
            "UPDATE inventory_batches SET remaining_quantity=%s, status=%s WHERE batch_id=%s",
            (left, "consumed" if left <= 0 else "active", batch["id"]),
            mode="none",
        )
        remaining -= used
    rows = run_sql(
        f"{INVENTORY_SELECT} WHERE b.product_id=%s{scope} "
        "ORDER BY b.expiry_date, b.purchase_date, b.batch_id",
        (product_id,) + scope_params,
        mode="all",
    )
    return ok([serialize_batch(row) for row in rows])


# --------------------------------------------------------------------------- #
# Pengguna
# --------------------------------------------------------------------------- #
USER_FIELDS = "user_id id, name, email, role, created_at"


@app.get("/api/users")
def list_users(search: Optional[str] = Query(None), user=Depends(auth)):
    pattern = f"%{search}%" if search else "%"
    return ok(
        run_sql(
            f"SELECT {USER_FIELDS} FROM users WHERE name LIKE %s OR email LIKE %s ORDER BY name",
            (pattern, pattern),
            mode="all",
        )
    )


@app.put("/api/users/{item_id}")
def update_user(item_id: int, body: UserUpdate, user=Depends(auth)):
    data = body.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(400, "Tidak ada data untuk diperbarui")
    if data.get("role") not in (None, "admin", "user"):
        raise HTTPException(400, "Role harus admin atau user")
    if "password" in data:
        data["password_hash"] = bcrypt.hashpw(
            data.pop("password").encode(), bcrypt.gensalt()
        ).decode()
    assignments = ",".join(f"{column}=%s" for column in data)
    run_sql(
        f"UPDATE users SET {assignments} WHERE user_id=%s",
        tuple(data.values()) + (item_id,),
        mode="none",
    )
    row = run_sql(f"SELECT {USER_FIELDS} FROM users WHERE user_id=%s", (item_id,), mode="one")
    if not row:
        raise HTTPException(404, "Pengguna tidak ditemukan")
    return ok(row)


@app.delete("/api/users/{item_id}", status_code=204)
def delete_user(item_id: int, user=Depends(auth)):
    if not run_sql("SELECT user_id FROM users WHERE user_id=%s", (item_id,), mode="one"):
        raise HTTPException(404, "Pengguna tidak ditemukan")
    run_sql("DELETE FROM users WHERE user_id=%s", (item_id,), mode="none")
