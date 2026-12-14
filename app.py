import os
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "scms_secret_key_cmpe341"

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

    if session["app_role"] == "admin":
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
    else:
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

    cur.close()
    conn.close()
    return render_template("dashboard.html", facilities=facilities, staff_list=staff_list, reservations=reservations, service_calls=service_calls)

# --- INSERT: Facility Reservation ---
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

# --- UPDATE: Facility Reservation ---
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

        # Normal kullanıcı başkasının kaydını değiştiremez ve Cancelled kaydı tekrar Active yapamaz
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
    
# --- DELETE: Facility Reservation ---
@app.route("/reservations/delete/<int:res_id>", methods=["POST"])
def delete_reservation(res_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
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

# --- INSERT: Service Call ---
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

# --- UPDATE: Service Call (Admin Role) ---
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

# --- DELETE: Service Call ---
@app.route("/calls/delete/<int:call_id>", methods=["POST"])
def delete_call(call_id):
    if "user_id" not in session:
        return redirect(url_for("login"))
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

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80)
