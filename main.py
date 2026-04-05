from fastapi import FastAPI, Form, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from jose import jwt, JWTError
import sqlite3, math

SECRET = "medfinder_secret_2026"
ALGORITHM = "HS256"

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB = "medfinder.db"

# ---------- INIT ----------
def init_db():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, username TEXT UNIQUE,
        password TEXT, phone TEXT, role TEXT DEFAULT 'user')""")

    cur.execute("""CREATE TABLE IF NOT EXISTS medicines(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT, company TEXT, quantity INTEGER,
        shop TEXT, address TEXT,
        latitude REAL, longitude REAL, mobileno TEXT)""")

    cur.execute("""CREATE TABLE IF NOT EXISTS feedback(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT, message TEXT, rating INTEGER,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP)""")

    # Add role column if missing (migration)
    try:
        cur.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'user'")
    except:
        pass

    # Add created_at column if missing (migration)
    try:
        cur.execute("ALTER TABLE feedback ADD COLUMN created_at DATETIME DEFAULT NULL")
    except:
        pass

    # Add created_at column to feedback if missing (migration)
    try:
        cur.execute("ALTER TABLE feedback ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP")
    except:
        pass

    conn.commit()
    conn.close()

init_db()

# ---------- HELPERS ----------
def get_db():
    return sqlite3.connect(DB)

def haversine(lat1, lon1, lat2, lon2):
    R = 6371
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(dlambda/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

def verify_token(token: str):
    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        return payload.get("username")
    except JWTError:
        return None

# ---------- REGISTER ----------
@app.post("/register")
def register(name: str = Form(...), username: str = Form(...),
             password: str = Form(...), phone: str = Form(...)):
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO users(name,username,password,phone,role) VALUES(?,?,?,?,?)",
                    (name, username, password, phone, 'user'))
        conn.commit()
        return {"status": "success"}
    except:
        return {"status": "exists"}
    finally:
        conn.close()

# ---------- LOGIN (JWT) ----------
@app.post("/login")
def login(username: str = Form(...), password: str = Form(...)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT id, name, username, role FROM users WHERE username=? AND password=?",
                (username, password))
    user = cur.fetchone()
    conn.close()

    if not user:
        return {"status": "invalid"}

    token = jwt.encode({
        "id": user[0],
        "name": user[1],
        "username": user[2],
        "role": user[3] or "user"
    }, SECRET, algorithm=ALGORITHM)

    return {
        "status": "success",
        "token": token,
        "username": user[2],
        "name": user[1],
        "role": user[3] or "user"
    }

# ---------- PROFILE ----------
@app.get("/profile")
def profile(username: str):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT name, username, phone FROM users WHERE username=?", (username,))
    u = cur.fetchone()
    conn.close()
    if not u:
        raise HTTPException(404, "Not found")
    return {"name": u[0], "username": u[1], "phone": u[2]}

@app.post("/update-profile")
def update_profile(username: str = Form(...), name: str = Form(...), phone: str = Form(...)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE users SET name=?, phone=? WHERE username=?", (name, phone, username))
    conn.commit()
    conn.close()
    return {"status": "updated"}

# ---------- SEARCH (with distance sort) ----------
@app.get("/search")
def search(medicine: str, lat: float = None, lon: float = None):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
    SELECT id, name, company, quantity, shop, address, latitude, longitude, mobileno
    FROM medicines WHERE name LIKE ? AND quantity > 0
    """, ('%' + medicine + '%',))
    rows = cur.fetchall()
    conn.close()

    results = []
    for r in rows:
        dist = None
        if lat and lon and r[6] and r[7]:
            dist = round(haversine(lat, lon, r[6], r[7]), 2)

        results.append({
            "id": r[0], "name": r[1], "company": r[2], "quantity": r[3],
            "shop": r[4], "address": r[5],
            "lat": r[6], "lon": r[7], "mobile": r[8],
            "distance": dist
        })

    # Sort by distance if available
    results.sort(key=lambda x: x["distance"] if x["distance"] is not None else 9999)
    return results

# ---------- FEEDBACK ----------
@app.post("/feedback")
def feedback(username: str = Form(...), message: str = Form(...), rating: int = Form(...)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("INSERT INTO feedback(username,message,rating) VALUES(?,?,?)",
                (username, message, rating))
    conn.commit()
    conn.close()
    return {"status": "saved"}

# ---------- ADMIN: GET ALL DATA ----------
@app.get("/admin")
def admin(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Unauthorized")
    tok = authorization.replace("Bearer ", "")
    uname = verify_token(tok)
    if not uname:
        raise HTTPException(401, "Invalid token")
    conn = get_db()
    cur = conn.cursor()
    u = cur.execute("SELECT role FROM users WHERE username=?", (uname,)).fetchone()
    if not u or u[0] != 'admin':
        conn.close()
        raise HTTPException(403, "Admins only")

    users = cur.execute("SELECT id,name,username,phone,role FROM users").fetchall()
    meds = cur.execute("SELECT id,name,company,quantity,shop,address,latitude,longitude,mobileno FROM medicines").fetchall()
    fb = cur.execute("SELECT id,username,message,rating,created_at FROM feedback").fetchall()

    conn.close()

    return {
        "users": [{"id":u[0],"name":u[1],"username":u[2],"phone":u[3],"role":u[4]} for u in users],
        "medicines": [{"id":m[0],"name":m[1],"company":m[2],"quantity":m[3],"shop":m[4],"address":m[5],"lat":m[6],"lon":m[7],"mobile":m[8]} for m in meds],
        "feedback": [{"id":f[0],"username":f[1],"message":f[2],"rating":f[3],"created_at":f[4]} for f in fb]
    }

# ---------- ADMIN: ADD MEDICINE ----------
@app.post("/admin/add-medicine")
def add_medicine(
    name: str = Form(...), company: str = Form(...),
    quantity: int = Form(...), shop: str = Form(...),
    address: str = Form(...), latitude: float = Form(None),
    longitude: float = Form(None), mobileno: str = Form(...)
):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""INSERT INTO medicines(name,company,quantity,shop,address,latitude,longitude,mobileno)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (name, company, quantity, shop, address, latitude, longitude, mobileno))
    conn.commit()
    mid = cur.lastrowid
    conn.close()
    return {"status": "added", "id": mid}

# ---------- ADMIN: DELETE MEDICINE ----------
@app.delete("/admin/medicine/{mid}")
def delete_medicine(mid: int):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("DELETE FROM medicines WHERE id=?", (mid,))
    conn.commit()
    conn.close()
    return {"status": "deleted"}

# ---------- ADMIN: UPDATE MEDICINE QUANTITY ----------
@app.post("/admin/update-quantity")
def update_qty(id: int = Form(...), quantity: int = Form(...)):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE medicines SET quantity=? WHERE id=?", (quantity, id))
    conn.commit()
    conn.close()
    return {"status": "updated"}

# ---------- STATS ----------
@app.get("/stats")
def stats():
    conn = get_db()
    cur = conn.cursor()
    users = cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    meds = cur.execute("SELECT COUNT(*) FROM medicines").fetchone()[0]
    fb = cur.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
    avg_rating = cur.execute("SELECT AVG(rating) FROM feedback WHERE rating > 0").fetchone()[0]
    conn.close()
    return {
        "users": users, "medicines": meds,
        "feedback": fb, "avg_rating": round(avg_rating or 0, 1)
    }