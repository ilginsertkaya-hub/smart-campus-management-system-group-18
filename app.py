import os
import re
from datetime import datetime, timedelta, date
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "scms_secret_key_cmpe341"

ALLOWED_SPOTS = {
    "Engineering Open Lot": ["A-01", "A-02", "A-03", "A-04", "A-05"],
    "Architecture Open Lot": ["B-01", "B-02", "B-03", "B-04", "B-05"],
    "Library Underground Lot": ["C-01", "C-02", "C-03", "C-04", "C-05"],
}
PLATE_REGEX = re.compile(r"^(0[1-9]|[1-7][0-9]|8[01])[A-Z]{1,3}[0-9]{2,4}$")

def normalize_plate(raw_plate: str) -> str:
    cleaned = raw_plate.replace("i", "I").replace("İ", "I").replace("ı", "I").upper()
    return re.sub(r"[^A-Z0-9]", "", cleaned)

def get_db():
    return psycopg2.connect(
        host=os.environ.get("DB_HOST", "db"),
        dbname=os.environ.get("DB_NAME", "scms_db"),
        user=os.environ.get("DB_USER", "scms_admin"),
        password=os.environ.get("DB_PASS", "scms_password"),
        cursor_factory=RealDictCursor
    )

def init_passwords():
    try:
        conn = get_db()
        cur = conn.cursor()
        hashed = generate_password_hash("123456")
        cur.execute("UPDATE campus_user SET password_hash = %s WHERE password_hash = 'placeholder'", (hashed,))
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print("Init password note:", e)

with app.app_context():
    init_passwords()

@app.route("/", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT * FROM campus_user WHERE username = %s", (username,))
        user = cur.fetchone()
        cur.close()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["user_id"]
            session["username"] = user["username"]
            session["full_name"] = f"{user['first_name']} {user['last_name']}"
            session["app_role"] = user["app_role"]
            return redirect(url_for("dashboard"))
        else:
            flash("Invalid username or password!", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    
    conn = get_db()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT rf.*, b.building_name 
        FROM room_facility rf 
        JOIN building b ON rf.building_id = b.building_id 
        ORDER BY b.building_name, rf.facility_name_or_code
    """)
    facilities = cur.fetchall()

    cur.execute("SELECT * FROM staff WHERE role IN ('Cleaning', 'Maintenance') ORDER BY first_name")
    staff_list = cur.fetchall()

    cur.execute("SELECT * FROM staff WHERE role = 'Driver' ORDER BY first_name")
    drivers = cur.fetchall()

    cur.execute("""
        SELECT parking_area_name, spot_number, TO_CHAR(reservation_date, 'YYYY-MM-DD') AS res_date
        FROM parking_spot_reservation
        WHERE status = 'Active'
    """)
    active_parking = cur.fetchall()

    if session["app_role"] == "admin":
        cur.execute("""
            SELECT st.*, s.first_name || ' ' || s.last_name AS driver_name,
                   (SELECT COUNT(*) FROM shuttle_booking sb WHERE sb.trip_id = st.trip_id AND sb.status <> 'Cancelled') AS booked_count
            FROM shuttle_trip st
            JOIN staff s ON st.driver_staff_id = s.staff_id
            ORDER BY st.departure_time DESC
        """)
        shuttle_trips = cur.fetchall()

        cur.execute("""
            SELECT fr.*, rf.facility_name_or_code, b.building_name, u.username
            FROM facility_reservation fr
            JOIN room_facility rf ON fr.facility_id = rf.facility_id
            JOIN building b ON rf.building_id = b.building_id
            JOIN campus_user u ON fr.user_id = u.user_id
            ORDER BY fr.start_time DESC
        """)
        reservations = cur.fetchall()

        cur.execute("""
            SELECT sc.*, rf.facility_name_or_code, b.building_name, 
                   u.username AS reporter, s.first_name || ' ' || s.last_name AS staff_name
            FROM service_call sc
            JOIN room_facility rf ON sc.facility_id = rf.facility_id
            JOIN building b ON rf.building_id = b.building_id
            JOIN campus_user u ON sc.reported_by_user_id = u.user_id
            LEFT JOIN staff s ON sc.assigned_staff_id = s.staff_id
            ORDER BY sc.created_at DESC
        """)
        service_calls = cur.fetchall()

        cur.execute("""
            SELECT pr.*, u.username
            FROM parking_spot_reservation pr
            JOIN campus_user u ON pr.user_id = u.user_id
            ORDER BY pr.reservation_date DESC, pr.parking_res_id DESC
        """)
        parking_reservations = cur.fetchall()

        cur.execute("""
            SELECT sb.*, st.route_name, st.departure_time, u.username,
                   s.first_name || ' ' || s.last_name AS driver_name
            FROM shuttle_booking sb
            JOIN shuttle_trip st ON sb.trip_id = st.trip_id
            JOIN campus_user u ON sb.user_id = u.user_id
            JOIN staff s ON st.driver_staff_id = s.staff_id
            ORDER BY st.departure_time DESC, sb.queue_number ASC
        """)
        shuttle_bookings = cur.fetchall()
    else:
        cur.execute("""
            SELECT st.*, s.first_name || ' ' || s.last_name AS driver_name,
                   (SELECT COUNT(*) FROM shuttle_booking sb WHERE sb.trip_id = st.trip_id AND sb.status <> 'Cancelled') AS booked_count
            FROM shuttle_trip st
            JOIN staff s ON st.driver_staff_id = s.staff_id
            WHERE st.departure_time >= (NOW() AT TIME ZONE 'Europe/Istanbul')
            ORDER BY st.departure_time ASC
        """)
        shuttle_trips = cur.fetchall()

        cur.execute("""
            SELECT fr.*, rf.facility_name_or_code, b.building_name, u.username
            FROM facility_reservation fr
            JOIN room_facility rf ON fr.facility_id = rf.facility_id
            JOIN building b ON rf.building_id = b.building_id
            JOIN campus_user u ON fr.user_id = u.user_id
            WHERE fr.user_id = %s
            ORDER BY fr.start_time DESC
        """, (session["user_id"],))
        reservations = cur.fetchall()

        cur.execute("""
            SELECT sc.*, rf.facility_name_or_code, b.building_name, 
                   u.username AS reporter, s.first_name || ' ' || s.last_name AS staff_name
            FROM service_call sc
            JOIN room_facility rf ON sc.facility_id = rf.facility_id
            JOIN building b ON rf.building_id = b.building_id
            JOIN campus_user u ON sc.reported_by_user_id = u.user_id
            LEFT JOIN staff s ON sc.assigned_staff_id = s.staff_id
            WHERE sc.reported_by_user_id = %s
            ORDER BY sc.created_at DESC
        """, (session["user_id"],))
        service_calls = cur.fetchall()

        cur.execute("""
            SELECT pr.*, u.username
            FROM parking_spot_reservation pr
            JOIN campus_user u ON pr.user_id = u.user_id
            WHERE pr.user_id = %s
            ORDER BY pr.reservation_date DESC, pr.parking_res_id DESC
        """, (session["user_id"],))
        parking_reservations = cur.fetchall()

        cur.execute("""
            SELECT sb.*, st.route_name, st.departure_time, u.username,
                   s.first_name || ' ' || s.last_name AS driver_name
            FROM shuttle_booking sb
            JOIN shuttle_trip st ON sb.trip_id = st.trip_id
            JOIN campus_user u ON sb.user_id = u.user_id
            JOIN staff s ON st.driver_staff_id = s.staff_id
            WHERE sb.user_id = %s
            ORDER BY st.departure_time DESC
        """, (session["user_id"],))
        shuttle_bookings = cur.fetchall()

    cur.close()
    conn.close()
    return render_template(
        "dashboard.html",
        facilities=facilities,
        staff_list=staff_list,
        drivers=drivers,
        shuttle_trips=shuttle_trips,
        reservations=reservations,
        service_calls=service_calls,
        parking_reservations=parking_reservations,
        shuttle_bookings=shuttle_bookings,
        active_parking=active_parking
    )

# --- FACILITY RESERVATION ---
@app.route("/reservations/add", methods=["POST"])
def add_reservation():
    if "user_id" not in session:
        return redirect(url_for("login"))
    facility_id = request.form.get("facility_id")
    start_time = request.form.get("start_time")
    end_time = request.form.get("end_time")
    attendee_count = request.form.get("attendee_count")
    
    try:
        start_dt = datetime.fromisoformat(start_time)
        end_dt = datetime.fromisoformat(end_time)
        now_tr = (datetime.utcnow() + timedelta(hours=3)).replace(second=0, microsecond=0)

        if start_dt < now_tr:
            flash("Invalid date/time: You cannot create a reservation in the past!", "danger")
            return redirect(url_for("dashboard"))
        if end_dt <= start_dt:
            flash("Invalid date/time: End time must be after start time!", "danger")
            return redirect(url_for("dashboard"))
    except ValueError:
        flash("Invalid date/time format!", "danger")
        return redirect(url_for("dashboard"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO facility_reservation (user_id, facility_id, start_time, end_time, attendee_count, status)
            VALUES (%s, %s, %s, %s, %s, 'Active')
        """, (session["user_id"], facility_id, start_time, end_time, attendee_count))
        conn.commit()
        flash("Reservation created successfully!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Database Constraint / Trigger Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/reservations/update/<int:res_id>", methods=["POST"])
def update_reservation(res_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    attendee_count = request.form.get("attendee_count")
    status = request.form.get("status")
    
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, status FROM facility_reservation WHERE reservation_id = %s", (res_id,))
        res = cur.fetchone()
        if not res:
            flash("Reservation not found.", "danger")
            return redirect(url_for("dashboard"))

        if session.get("app_role") != "admin":
            if res["user_id"] != session["user_id"]:
                flash("Unauthorized: You can only update your own reservations.", "danger")
                return redirect(url_for("dashboard"))
            if res["status"] == "Cancelled":
                flash("Action denied: Cancelled reservations cannot be reactivated by standard users.", "danger")
                return redirect(url_for("dashboard"))

        cur.execute("""
            UPDATE facility_reservation 
            SET attendee_count = %s, status = %s 
            WHERE reservation_id = %s
        """, (attendee_count, status, res_id))
        conn.commit()
        flash("Reservation updated successfully!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Update Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))
    
@app.route("/reservations/delete/<int:res_id>", methods=["POST"])
def delete_reservation(res_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can delete reservations.", "danger")
        return redirect(url_for("dashboard"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM facility_reservation WHERE reservation_id = %s", (res_id,))
        conn.commit()
        flash("Reservation deleted successfully!", "warning")
    except Exception as e:
        conn.rollback()
        flash(f"Delete Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

# --- SERVICE CALLS ---
@app.route("/calls/add", methods=["POST"])
def add_call():
    if "user_id" not in session:
        return redirect(url_for("login"))
    facility_id = request.form.get("facility_id")
    issue_type = request.form.get("issue_type")
    description = request.form.get("description")
    
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO service_call (facility_id, reported_by_user_id, issue_type, description, status)
            VALUES (%s, %s, %s, %s, 'Pending')
        """, (facility_id, session["user_id"], issue_type, description))
        conn.commit()
        flash("Service call reported successfully!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/calls/update/<int:call_id>", methods=["POST"])
def update_call(call_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can update service calls.", "danger")
        return redirect(url_for("dashboard"))
    staff_id = request.form.get("assigned_staff_id") or None
    status = request.form.get("status")
    
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE service_call 
            SET assigned_staff_id = %s, status = %s 
            WHERE call_id = %s
        """, (staff_id, status, call_id))
        conn.commit()
        flash("Service call updated!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Constraint Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/calls/delete/<int:call_id>", methods=["POST"])
def delete_call(call_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can delete service calls.", "danger")
        return redirect(url_for("dashboard"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM service_call WHERE call_id = %s", (call_id,))
        conn.commit()
        flash("Service call deleted!", "warning")
    except Exception as e:
        conn.rollback()
        flash(f"Delete Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

# --- PARKING SPOT RESERVATIONS ---
@app.route("/parking/add", methods=["POST"])
def add_parking():
    if "user_id" not in session:
        return redirect(url_for("login"))
    parking_area_name = request.form.get("parking_area_name")
    spot_number = request.form.get("spot_number", "").strip().upper()
    license_plate = normalize_plate(request.form.get("license_plate", ""))
    reservation_date = request.form.get("reservation_date")

    if parking_area_name not in ALLOWED_SPOTS or spot_number not in ALLOWED_SPOTS[parking_area_name]:
        flash("Invalid parking area or spot selection!", "danger")
        return redirect(url_for("dashboard"))

    if not PLATE_REGEX.match(license_plate):
        flash("Invalid license plate! Enter a valid Turkish plate (e.g., 06ABC123 or 34AB1234).", "danger")
        return redirect(url_for("dashboard"))

    try:
        res_date = date.fromisoformat(reservation_date)
        today_tr = (datetime.utcnow() + timedelta(hours=3)).date()
        if res_date < today_tr:
            flash("Invalid date: Cannot reserve a parking spot in the past!", "danger")
            return redirect(url_for("dashboard"))
    except ValueError:
        flash("Invalid date format!", "danger")
        return redirect(url_for("dashboard"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO parking_spot_reservation (user_id, parking_area_name, spot_number, license_plate, reservation_date, status)
            VALUES (%s, %s, %s, %s, %s, 'Active')
        """, (session["user_id"], parking_area_name, spot_number, license_plate, reservation_date))
        conn.commit()
        flash("Parking spot reserved successfully!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Parking Trigger / Constraint Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/parking/update/<int:parking_id>", methods=["POST"])
def update_parking(parking_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    license_plate = normalize_plate(request.form.get("license_plate", ""))
    status = request.form.get("status")

    if not PLATE_REGEX.match(license_plate):
        flash("Invalid license plate! Enter a valid Turkish plate (e.g., 06ABC123).", "danger")
        return redirect(url_for("dashboard"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, status FROM parking_spot_reservation WHERE parking_res_id = %s", (parking_id,))
        rec = cur.fetchone()
        if not rec:
            flash("Parking reservation not found.", "danger")
            return redirect(url_for("dashboard"))

        if session.get("app_role") != "admin":
            if rec["user_id"] != session["user_id"]:
                flash("Unauthorized: You can only update your own parking reservations.", "danger")
                return redirect(url_for("dashboard"))
            if rec["status"] == "Cancelled":
                flash("Action denied: Cancelled parking reservations cannot be reactivated.", "danger")
                return redirect(url_for("dashboard"))

        cur.execute("""
            UPDATE parking_spot_reservation
            SET license_plate = %s, status = %s
            WHERE parking_res_id = %s
        """, (license_plate, status, parking_id))
        conn.commit()
        flash("Parking reservation updated!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Parking Update Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/parking/delete/<int:parking_id>", methods=["POST"])
def delete_parking(parking_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can delete parking reservations.", "danger")
        return redirect(url_for("dashboard"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM parking_spot_reservation WHERE parking_res_id = %s", (parking_id,))
        conn.commit()
        flash("Parking reservation deleted!", "warning")
    except Exception as e:
        conn.rollback()
        flash(f"Delete Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

# --- SHUTTLE TRIPS (Admin Management) ---
@app.route("/shuttle/trips/add", methods=["POST"])
def add_shuttle_trip():
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can schedule shuttle trips.", "danger")
        return redirect(url_for("dashboard"))
    driver_staff_id = request.form.get("driver_staff_id")
    route_name = request.form.get("route_name", "").strip()
    departure_time = request.form.get("departure_time")
    capacity = request.form.get("capacity")

    try:
        dep_dt = datetime.fromisoformat(departure_time)
        now_tr = (datetime.utcnow() + timedelta(hours=3)).replace(second=0, microsecond=0)
        if dep_dt < now_tr:
            flash("Invalid departure time: Cannot schedule a shuttle in the past!", "danger")
            return redirect(url_for("dashboard"))
    except ValueError:
        flash("Invalid date/time format!", "danger")
        return redirect(url_for("dashboard"))

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO shuttle_trip (driver_staff_id, route_name, departure_time, capacity)
            VALUES (%s, %s, %s, %s)
        """, (driver_staff_id, route_name, departure_time, capacity))
        conn.commit()
        flash("Shuttle trip scheduled successfully!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Shuttle Trip Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/shuttle/trips/update/<int:trip_id>", methods=["POST"])
def update_shuttle_trip(trip_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can update shuttle trips.", "danger")
        return redirect(url_for("dashboard"))
    driver_staff_id = request.form.get("driver_staff_id")
    capacity = request.form.get("capacity")

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            UPDATE shuttle_trip
            SET driver_staff_id = %s, capacity = %s
            WHERE trip_id = %s
        """, (driver_staff_id, capacity, trip_id))
        conn.commit()
        flash("Shuttle trip updated!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Shuttle Trip Update Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/shuttle/trips/delete/<int:trip_id>", methods=["POST"])
def delete_shuttle_trip(trip_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can delete shuttle trips.", "danger")
        return redirect(url_for("dashboard"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM shuttle_trip WHERE trip_id = %s", (trip_id,))
        conn.commit()
        flash("Shuttle trip deleted!", "warning")
    except Exception as e:
        conn.rollback()
        flash(f"Delete Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

# --- SHUTTLE BOOKINGS ---
@app.route("/shuttle/book", methods=["POST"])
def book_shuttle():
    if "user_id" not in session:
        return redirect(url_for("login"))
    trip_id = request.form.get("trip_id")

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT 1 FROM shuttle_trip
            WHERE trip_id = %s AND departure_time >= (NOW() AT TIME ZONE 'Europe/Istanbul')
        """, (trip_id,))
        if not cur.fetchone():
            flash("Invalid selection: This shuttle trip has already departed!", "danger")
            return redirect(url_for("dashboard"))

        cur.execute("SELECT COALESCE(MAX(queue_number), 0) + 1 AS next_q FROM shuttle_booking WHERE trip_id = %s", (trip_id,))
        next_q = cur.fetchone()["next_q"]

        cur.execute("""
            INSERT INTO shuttle_booking (trip_id, user_id, queue_number, status)
            VALUES (%s, %s, %s, 'Confirmed')
        """, (trip_id, session["user_id"], next_q))
        conn.commit()
        flash(f"Shuttle seat booked! Your queue number is #{next_q}.", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Shuttle Booking Constraint / Trigger Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/shuttle/bookings/update/<int:booking_id>", methods=["POST"])
def update_shuttle_booking(booking_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
    status = request.form.get("status")

    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT user_id, status FROM shuttle_booking WHERE booking_id = %s", (booking_id,))
        bk = cur.fetchone()
        if not bk:
            flash("Booking not found.", "danger")
            return redirect(url_for("dashboard"))

        if session.get("app_role") != "admin":
            if bk["user_id"] != session["user_id"]:
                flash("Unauthorized: You can only update your own shuttle bookings.", "danger")
                return redirect(url_for("dashboard"))
            if bk["status"] == "Cancelled":
                flash("Action denied: Cancelled shuttle bookings cannot be reactivated.", "danger")
                return redirect(url_for("dashboard"))
            if status not in ("Confirmed", "Cancelled"):
                flash("Action denied: Only drivers/admins can mark passengers as Boarded.", "danger")
                return redirect(url_for("dashboard"))

        cur.execute("UPDATE shuttle_booking SET status = %s WHERE booking_id = %s", (status, booking_id))
        conn.commit()
        flash("Shuttle booking updated!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"Shuttle Update Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

@app.route("/shuttle/bookings/delete/<int:booking_id>", methods=["POST"])
def delete_shuttle_booking(booking_id):
    if session.get("app_role") != "admin":
        flash("Unauthorized: Only admins can delete shuttle bookings.", "danger")
        return redirect(url_for("dashboard"))
    conn = get_db()
    cur = conn.cursor()
    try:
        cur.execute("DELETE FROM shuttle_booking WHERE booking_id = %s", (booking_id,))
        conn.commit()
        flash("Shuttle booking deleted!", "warning")
    except Exception as e:
        conn.rollback()
        flash(f"Delete Error: {e.pgerror or str(e)}", "danger")
    finally:
        cur.close()
        conn.close()
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80)
