import os
import re
import json
import uuid
import random
import sqlite3
from datetime import datetime, date, timedelta
from functools import wraps
from flask import Flask, request, jsonify, render_template, session
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "routemate.db")

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-secret-before-deployment")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")

# Demo schedules are generated for any valid Indian city pair. They are NOT live operator inventory.
CITIES = {
    "gwalior": (26.2183, 78.1828), "bhopal": (23.2599, 77.4126),
    "indore": (22.7196, 75.8577), "delhi": (28.6139, 77.2090),
    "agra": (27.1767, 78.0081), "jaipur": (26.9124, 75.7873),
    "mumbai": (19.0760, 72.8777), "pune": (18.5204, 73.8567),
    "nagpur": (21.1458, 79.0882), "jabalpur": (23.1815, 79.9864),
    "ujjain": (23.1793, 75.7849), "lucknow": (26.8467, 80.9462),
    "kanpur": (26.4499, 80.3319), "varanasi": (25.3176, 82.9739),
    "ahmedabad": (23.0225, 72.5714), "surat": (21.1702, 72.8311),
    "hyderabad": (17.3850, 78.4867), "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946), "chennai": (13.0827, 80.2707),
    "kolkata": (22.5726, 88.3639), "chandigarh": (30.7333, 76.7794),
    "amritsar": (31.6340, 74.8723), "dehradun": (30.3165, 78.0322),
    "haridwar": (29.9457, 78.1642), "raipur": (21.2514, 81.6296),
    "patna": (25.5941, 85.1376), "ranchi": (23.3441, 85.3096),
    "goa": (15.2993, 74.1240), "panaji": (15.4909, 73.8278),
    "kochi": (9.9312, 76.2673), "thiruvananthapuram": (8.5241, 76.9366),
    "nashik": (19.9975, 73.7898), "vadodara": (22.3072, 73.1812),
    "meerut": (28.9845, 77.7064), "gurugram": (28.4595, 77.0266),
    "noida": (28.5355, 77.3910), "faridabad": (28.4089, 77.3178),
    "mathura": (27.4924, 77.6737), "orchha": (25.3519, 78.6407),
    "jhansi": (25.4484, 78.5685), "satna": (24.6005, 80.8322),
    "rewa": (24.5362, 81.3037), "sagar": (23.8388, 78.7378),
    "kota": (25.2138, 75.8648), "jodhpur": (26.2389, 73.0243),
    "udaipur": (24.5854, 73.7125), "shimla": (31.1048, 77.1734),
    "manali": (32.2396, 77.1887), "ludhiana": (30.9010, 75.8573),
    "tirupati": (13.6288, 79.4192), "vijayawada": (16.5062, 80.6480),
    "visakhapatnam": (17.6868, 83.2185), "mysuru": (12.2958, 76.6394),
    "mysore": (12.2958, 76.6394), "madurai": (9.9252, 78.1198),
    "coimbatore": (11.0168, 76.9558), "pondicherry": (11.9416, 79.8083),
    "bhubaneswar": (20.2961, 85.8245), "cuttack": (20.4625, 85.8830),
    "guwahati": (26.1445, 91.7362), "siliguri": (26.7271, 88.3953),
    "shillong": (25.5788, 91.8933), "jammu": (32.7266, 74.8570),
    "srinagar": (34.0837, 74.7973)
}
OPERATORS = ["RouteMate Select", "Highway Express", "CityLink Travels", "RoadStar Coaches", "NorthStar Mobility", "InterCity Plus"]
BUS_TYPES = ["AC Seater", "AC Sleeper", "Volvo Multi-Axle", "Non-AC Seater", "AC Semi-Sleeper"]

def db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS buses(
          id TEXT PRIMARY KEY, source TEXT NOT NULL, destination TEXT NOT NULL,
          travel_date TEXT NOT NULL, operator TEXT NOT NULL, bus_type TEXT NOT NULL,
          departure TEXT NOT NULL, arrival TEXT NOT NULL, duration TEXT NOT NULL,
          fare INTEGER NOT NULL, total_seats INTEGER NOT NULL, rating REAL NOT NULL,
          UNIQUE(source,destination,travel_date,id)
        );
        CREATE TABLE IF NOT EXISTS bookings(
          id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT UNIQUE NOT NULL,
          bus_id TEXT NOT NULL, travel_date TEXT NOT NULL, passenger_name TEXT NOT NULL,
          mobile TEXT NOT NULL, email TEXT, seats TEXT NOT NULL, total INTEGER NOT NULL,
          status TEXT NOT NULL DEFAULT 'CONFIRMED', created_at TEXT NOT NULL,
          FOREIGN KEY(bus_id) REFERENCES buses(id)
        );
        CREATE TABLE IF NOT EXISTS holds(
          id INTEGER PRIMARY KEY AUTOINCREMENT, bus_id TEXT NOT NULL,
          travel_date TEXT NOT NULL, seat TEXT NOT NULL, hold_token TEXT NOT NULL,
          expires_at TEXT NOT NULL, UNIQUE(bus_id,travel_date,seat)
        );
        CREATE TABLE IF NOT EXISTS feedback(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          rating INTEGER NOT NULL, comment TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS admins(
          username TEXT PRIMARY KEY, password_hash TEXT NOT NULL
        );
        """)
        if not con.execute("SELECT 1 FROM admins WHERE username='admin'").fetchone():
            # Change these credentials before any public deployment.
            con.execute("INSERT INTO admins VALUES(?,?)",
                        ("admin", generate_password_hash(os.environ.get("ROUTEMATE_ADMIN_PASSWORD", "RouteMate@123"))))

def clean_city(value):
    value = re.sub(r"\s+", " ", str(value or "").strip())
    if len(value) < 2 or len(value) > 50 or not re.fullmatch(r"[A-Za-z .'-]+", value):
        raise ValueError("Enter a valid Indian city name using letters only.")
    return value.title()

def coords(city):
    key = city.lower()
    if key in CITIES:
        return CITIES[key]
    # Unknown city names remain searchable in demo mode; stable pseudo-coordinates
    # make route duration/fare generation consistent, not geographically authoritative.
    rng = random.Random(key)
    return (8 + rng.random()*25, 68 + rng.random()*25)

def haversine_km(a, b):
    import math
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2-lat1, lon2-lon1
    x = math.sin(dlat/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371 * 2 * math.asin(math.sqrt(x))

def make_buses(source, destination, travel_date):
    seed = f"{source.lower()}|{destination.lower()}|{travel_date}"
    rng = random.Random(seed)
    distance = haversine_km(coords(source), coords(destination))
    distance = max(90, min(distance, 2200))
    count = rng.randint(5, 7)
    buses = []
    for i in range(count):
        dep_hour = [6, 8, 10, 14, 18, 20, 22][i]
        dep_min = rng.choice([0, 15, 30, 45])
        speed = rng.uniform(48, 66)
        hours = max(2, distance / speed + rng.uniform(.4, 1.2))
        total_mins = int(hours * 60)
        arrival_dt = datetime.combine(date.today(), datetime.min.time()) + timedelta(
            hours=dep_hour, minutes=dep_min + total_mins)
        departure = f"{dep_hour:02d}:{dep_min:02d}"
        arrival = arrival_dt.strftime("%H:%M") + (" +1 day" if arrival_dt.day > date.today().day else "")
        fare = int(max(299, distance * rng.uniform(1.05, 1.65) + (220 if i % 3 == 1 else 0)) // 10 * 10)
        bus = {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, seed + f"|{i}")),
            "source": source, "destination": destination, "travel_date": travel_date,
            "operator": OPERATORS[i % len(OPERATORS)], "bus_type": BUS_TYPES[(i + rng.randrange(5)) % len(BUS_TYPES)],
            "departure": departure, "arrival": arrival,
            "duration": f"{int(total_mins//60)}h {int(total_mins%60)}m",
            "fare": fare, "total_seats": 36, "rating": round(rng.uniform(3.8, 4.8), 1)
        }
        buses.append(bus)
    return buses

def ensure_buses(source, destination, travel_date):
    with db() as con:
        existing = con.execute("SELECT * FROM buses WHERE source=? AND destination=? AND travel_date=?",
                               (source, destination, travel_date)).fetchall()
        if existing:
            return [dict(r) for r in existing]
        buses = make_buses(source, destination, travel_date)
        for b in buses:
            con.execute("""INSERT OR IGNORE INTO buses
              (id,source,destination,travel_date,operator,bus_type,departure,arrival,duration,fare,total_seats,rating)
              VALUES(:id,:source,:destination,:travel_date,:operator,:bus_type,:departure,:arrival,:duration,:fare,:total_seats,:rating)""", b)
        return [dict(r) for r in con.execute(
            "SELECT * FROM buses WHERE source=? AND destination=? AND travel_date=? ORDER BY departure",
            (source, destination, travel_date)).fetchall()]

def seat_status(bus_id, travel_date):
    with db() as con:
        con.execute("DELETE FROM holds WHERE expires_at < ?", (datetime.utcnow().isoformat(),))
        booked = set()
        for row in con.execute("SELECT seats FROM bookings WHERE bus_id=? AND travel_date=? AND status='CONFIRMED'",
                               (bus_id, travel_date)):
            booked.update(json.loads(row["seats"]))
        held = {r["seat"] for r in con.execute(
            "SELECT seat FROM holds WHERE bus_id=? AND travel_date=? AND expires_at>?",
            (bus_id, travel_date, datetime.utcnow().isoformat()))}
        return booked, held

def api_error(message, status=400):
    return jsonify({"ok": False, "error": message}), status

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/search")
def search():
    try:
        source, destination = clean_city(request.args.get("from")), clean_city(request.args.get("to"))
        travel_date = request.args.get("date", "")
        parsed = date.fromisoformat(travel_date)
        if parsed < date.today():
            return api_error("Travel date cannot be in the past.")
        if source.lower() == destination.lower():
            return api_error("Source and destination must be different.")
        buses = ensure_buses(source, destination, travel_date)
        for b in buses:
            booked, held = seat_status(b["id"], travel_date)
            b["available_seats"] = b["total_seats"] - len(booked) - len(held)
            b["demo"] = True
        return jsonify({"ok": True, "buses": buses, "notice": "Demo schedules and fares only — not live operator inventory."})
    except ValueError as e:
        return api_error(str(e))
    except Exception:
        return api_error("Could not search right now. Check the city names and date.")

@app.get("/api/bus/<bus_id>/seats")
def seats(bus_id):
    travel_date = request.args.get("date", "")
    try:
        date.fromisoformat(travel_date)
        with db() as con:
            bus = con.execute("SELECT * FROM buses WHERE id=? AND travel_date=?", (bus_id, travel_date)).fetchone()
        if not bus:
            return api_error("Bus not found. Search again.", 404)
        booked, held = seat_status(bus_id, travel_date)
        all_seats = []
        for n in range(1, 37):
            row = (n-1)//4
            col = (n-1)%4
            all_seats.append({"seat": f"{'A' if col in (0,2) else 'B'}{row+1}{'W' if col in (0,2) else 'A'}{n}",
                              "number": n, "status": "booked" if str(n) in booked else "held" if str(n) in held else "available",
                              "preference": "window" if col in (0,3) else "aisle"})
        # Stable simple numbered labels are used by booking API.
        all_seats = [{"seat": str(n), "number": n,
                      "status": "booked" if str(n) in booked else "held" if str(n) in held else "available",
                      "preference": "window" if (n-1)%4 in (0,3) else "aisle"} for n in range(1,37)]
        return jsonify({"ok": True, "seats": all_seats})
    except ValueError:
        return api_error("Invalid travel date.")

@app.post("/api/hold")
def hold():
    data = request.get_json(silent=True) or {}
    bus_id, travel_date = str(data.get("bus_id","")), str(data.get("date",""))
    requested = [str(x) for x in data.get("seats", [])]
    if not requested or len(requested) > 6 or len(set(requested)) != len(requested) or not all(x.isdigit() and 1 <= int(x) <= 36 for x in requested):
        return api_error("Choose between 1 and 6 valid seats.")
    token = str(uuid.uuid4())
    expires = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    try:
        with db() as con:
            con.execute("DELETE FROM holds WHERE expires_at < ?", (datetime.utcnow().isoformat(),))
            bus = con.execute("SELECT id FROM buses WHERE id=? AND travel_date=?", (bus_id, travel_date)).fetchone()
            if not bus:
                return api_error("Bus not found. Search again.", 404)
            for seat in requested:
                booked = con.execute("SELECT seats FROM bookings WHERE bus_id=? AND travel_date=? AND status='CONFIRMED'",
                                     (bus_id, travel_date)).fetchall()
                if any(seat in json.loads(r["seats"]) for r in booked):
                    return api_error(f"Seat {seat} has already been booked. Refresh the seat map.")
                try:
                    con.execute("INSERT INTO holds(bus_id,travel_date,seat,hold_token,expires_at) VALUES(?,?,?,?,?)",
                                (bus_id, travel_date, seat, token, expires))
                except sqlite3.IntegrityError:
                    return api_error(f"Seat {seat} is temporarily held by another user. Choose another seat.")
        return jsonify({"ok": True, "hold_token": token, "expires_in": 300})
    except Exception:
        return api_error("Unable to hold seats. Please try again.")

@app.post("/api/book")
def book():
    data = request.get_json(silent=True) or {}
    name = re.sub(r"\s+", " ", str(data.get("name","")).strip())
    mobile = re.sub(r"\D", "", str(data.get("mobile","")))
    email = str(data.get("email","")).strip()[:120]
    bus_id, travel_date, token = str(data.get("bus_id","")), str(data.get("date","")), str(data.get("hold_token",""))
    seats = [str(x) for x in data.get("seats", [])]
    if len(name) < 2 or len(name) > 70 or not re.fullmatch(r"[A-Za-z .'-]+", name):
        return api_error("Enter a valid passenger name.")
    if not re.fullmatch(r"[6-9]\d{9}", mobile):
        return api_error("Enter a valid 10-digit Indian mobile number.")
    if not seats or len(seats) > 6 or len(set(seats)) != len(seats) or not token:
        return api_error("Your seat hold has expired. Select seats again.")
    try:
        with db() as con:
            con.execute("BEGIN IMMEDIATE")
            holds = con.execute("""SELECT seat FROM holds WHERE bus_id=? AND travel_date=? AND hold_token=? AND expires_at>?""",
                                (bus_id, travel_date, token, datetime.utcnow().isoformat())).fetchall()
            held = {r["seat"] for r in holds}
            if set(seats) != held:
                return api_error("Your seat hold expired or changed. Please select seats again.")
            bus = con.execute("SELECT fare FROM buses WHERE id=? AND travel_date=?", (bus_id, travel_date)).fetchone()
            if not bus:
                return api_error("Bus not found.", 404)
            ticket_id = "RM" + uuid.uuid4().hex[:9].upper()
            total = int(bus["fare"]) * len(seats)
            con.execute("""INSERT INTO bookings(ticket_id,bus_id,travel_date,passenger_name,mobile,email,seats,total,status,created_at)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (ticket_id,bus_id,travel_date,name,mobile,email,json.dumps(seats),total,"CONFIRMED",datetime.now().isoformat(timespec="minutes")))
            con.execute("DELETE FROM holds WHERE hold_token=?", (token,))
            row = con.execute("""SELECT b.*,s.operator,s.bus_type,s.source,s.destination,s.departure,s.arrival,s.duration,s.fare
                                 FROM bookings b JOIN buses s ON b.bus_id=s.id WHERE b.ticket_id=?""", (ticket_id,)).fetchone()
        return jsonify({"ok": True, "ticket": dict(row)})
    except Exception:
        return api_error("Booking could not be completed. Refresh and try again.")

@app.get("/api/ticket/<ticket_id>")
def ticket(ticket_id):
    with db() as con:
        row = con.execute("""SELECT b.*,s.operator,s.bus_type,s.source,s.destination,s.departure,s.arrival,s.duration,s.fare
                             FROM bookings b JOIN buses s ON b.bus_id=s.id WHERE b.ticket_id=?""",
                          (ticket_id.upper(),)).fetchone()
    return (jsonify({"ok": True, "ticket": dict(row)}) if row else api_error("Ticket not found.", 404))

@app.get("/api/history")
def history():
    mobile = re.sub(r"\D", "", request.args.get("mobile",""))
    if not re.fullmatch(r"[6-9]\d{9}", mobile):
        return api_error("Enter the 10-digit mobile number used for booking.")
    with db() as con:
        rows = con.execute("""SELECT b.*,s.operator,s.source,s.destination,s.departure,s.arrival,s.bus_type
                              FROM bookings b JOIN buses s ON b.bus_id=s.id
                              WHERE b.mobile=? ORDER BY b.id DESC""", (mobile,)).fetchall()
    return jsonify({"ok": True, "bookings": [dict(r) for r in rows]})

@app.post("/api/cancel")
def cancel():
    data = request.get_json(silent=True) or {}
    ticket_id = str(data.get("ticket_id","")).upper()
    mobile = re.sub(r"\D", "", str(data.get("mobile","")))
    with db() as con:
        row = con.execute("SELECT * FROM bookings WHERE ticket_id=? AND mobile=?", (ticket_id,mobile)).fetchone()
        if not row:
            return api_error("Ticket and mobile number did not match.", 404)
        if row["status"] == "CANCELLED":
            return api_error("This ticket is already cancelled.")
        con.execute("UPDATE bookings SET status='CANCELLED' WHERE ticket_id=?", (ticket_id,))
    return jsonify({"ok": True, "message": "Booking cancelled successfully."})

@app.post("/api/feedback")
def feedback():
    data = request.get_json(silent=True) or {}
    name = re.sub(r"\s+", " ", str(data.get("name","")).strip())[:60]
    comment = re.sub(r"\s+", " ", str(data.get("comment","")).strip())[:500]
    try:
        rating = int(data.get("rating", 0))
    except Exception:
        rating = 0
    if len(name) < 2 or len(comment) < 5 or rating not in range(1,6):
        return api_error("Please enter your name, a 1–5 rating and a comment of at least 5 characters.")
    with db() as con:
        con.execute("INSERT INTO feedback(name,rating,comment,created_at) VALUES(?,?,?,?)",
                    (name,rating,comment,datetime.now().isoformat(timespec="minutes")))
    return jsonify({"ok": True, "message": "Thank you for your feedback!"})

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin"):
            return api_error("Admin login required.", 401)
        return fn(*args, **kwargs)
    return wrapper

@app.post("/api/admin/login")
def admin_login():
    data = request.get_json(silent=True) or {}
    with db() as con:
        row = con.execute("SELECT * FROM admins WHERE username=?", (str(data.get("username","")),)).fetchone()
    if not row or not check_password_hash(row["password_hash"], str(data.get("password",""))):
        return api_error("Incorrect admin username or password.", 401)
    session["admin"] = row["username"]
    return jsonify({"ok": True, "message": "Admin login successful."})

@app.post("/api/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return jsonify({"ok": True})

@app.get("/api/admin/dashboard")
@admin_required
def admin_dashboard():
    with db() as con:
        bookings = con.execute("""SELECT b.*,s.operator,s.source,s.destination,s.departure
                                  FROM bookings b JOIN buses s ON b.bus_id=s.id ORDER BY b.id DESC LIMIT 100""").fetchall()
        feedback = con.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT 100").fetchall()
        total = con.execute("SELECT COUNT(*) n FROM bookings").fetchone()["n"]
        confirmed = con.execute("SELECT COUNT(*) n FROM bookings WHERE status='CONFIRMED'").fetchone()["n"]
    return jsonify({"ok": True, "total_bookings": total, "confirmed_bookings": confirmed,
                    "bookings": [dict(r) for r in bookings], "feedback": [dict(r) for r in feedback]})

@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return api_error("Endpoint not found.", 404)
    return render_template("index.html"), 404

if __name__ == "__main__":
    init_db()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host="127.0.0.1", port=5000)
else:
    init_db()

