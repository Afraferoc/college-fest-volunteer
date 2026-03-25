import os
import uuid
from flask import (
    Blueprint, render_template, request,
    redirect, session, flash, current_app, jsonify, url_for
)
from db import mysql
from werkzeug.security import check_password_hash, generate_password_hash
from datetime import datetime, timedelta


org_bp = Blueprint("organization", __name__)

# ── Schema note ──────────────────────────────────────────────────
# volunteer_activity.status  ENUM: 'pending' | 'approved' | 'rejected'
# volunteer_activity.role    VARCHAR(50):
#     ''          = just applied (pending review)
#     'assigned'  = org has assigned to a position
#     'submitted' = org submitted batch for approval (awaiting)
#
# activity_position has NO 'filled' column — we compute fill count
# from volunteer_activity dynamically.
# ─────────────────────────────────────────────────────────────────

# ── Auth guard ───────────────────────────────────────────────────
def org_required(f):
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get("role") != "organization":
            flash("Please log in as an organization.", "warning")
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated


# ── Email helpers ────────────────────────────────────────────────
def send_notification_email(to_email, volunteer_name, activity_name, position_title, reg_close):
    try:
        from flask_mail import Message
        from app import mail
        msg = Message(
            subject=f"New Volunteer Position: {position_title} — {activity_name}",
            recipients=[to_email],
            html=f"""
            <h2>New Volunteer Opportunity!</h2>
            <p>Hi {volunteer_name},</p>
            <p>A new position matching your skills is open:</p>
            <ul>
                <li><strong>Activity:</strong> {activity_name}</li>
                <li><strong>Position:</strong> {position_title}</li>
                <li><strong>Registration closes:</strong> {reg_close}</li>
            </ul>
            <p>Log in to your dashboard to apply.</p>
            """
        )
        mail.send(msg)
    except Exception:
        pass


def send_approval_email(to_email, volunteer_name, activity_name, position_title, approved=True):
    try:
        from flask_mail import Message
        from app import mail
        word = "Approved" if approved else "Rejected"
        msg = Message(
            subject=f"Volunteer Application {word}: {position_title} — {activity_name}",
            recipients=[to_email],
            html=f"""
            <h2>Application {word}</h2>
            <p>Hi {volunteer_name},</p>
            <p>Your application for <strong>{position_title}</strong> in
               <strong>{activity_name}</strong> has been
               <strong>{'approved' if approved else 'rejected'}</strong>.</p>
            {'<p>Congratulations! Log in to your volunteer dashboard for details.</p>'
             if approved else
             '<p>Unfortunately your application was not accepted this time.</p>'}
            """
        )
        mail.send(msg)
    except Exception:
        pass


# ── Org context helper ───────────────────────────────────────────
def get_org_context(org_id):
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT name, email, phone, address, representative, profile_picture
        FROM organization WHERE org_id=%s
    """, (org_id,))
    org = cur.fetchone()
    cur.close()
    return {
        "org_name":           org[0] if org else "Organization",
        "org_email":          org[1] if org else "",
        "org_phone":          org[2] if org else "",
        "org_address":        org[3] if org else "",
        "org_representative": org[4] if org else "",
        "org_picture":        org[5] if org else None,
    }


# ── Workflow helpers ─────────────────────────────────────────────
# Maps (status, role) → display label used in the template
def workflow_label(status, role):
    status = (status or '').capitalize()
    role   = (role   or '').capitalize()
    if status == 'Approved': return 'Approved'
    if status == 'Rejected': return 'Rejected'
    if role   == 'Submitted': return 'Awaiting Approval'
    if role   == 'Assigned':  return 'Assigned'
    return 'Applied'


# ================================================================
# LOGIN
# ================================================================
@org_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email    = request.form["email"]
        password = request.form["password"]

        cur = mysql.connection.cursor()
        cur.execute("SELECT org_id, password FROM organization WHERE email=%s", (email,))
        user = cur.fetchone()
        cur.close()

        if user and check_password_hash(user[1], password):
            session["user_id"] = user[0]
            session["role"]    = "organization"
            return redirect("/organization/dashboard")

        flash("Invalid email or password", "error")
        return redirect("/organization/login")

    return render_template("login.html")


# ================================================================
# DASHBOARD
# ================================================================
@org_bp.route("/dashboard")
@org_required
def dashboard():
    org_id = session["user_id"]
    ctx    = get_org_context(org_id)

    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT activity_id, activity_name, type, start_date, end_date,
               place, '' AS description, NULL AS reg_open, reg_close,
               total_positions AS position_count,
               CASE 
                 WHEN reg_close IS NULL OR NOW() <= reg_close THEN total_applicants
                 ELSE approved_volunteers
               END AS volunteer_count
        FROM v_activity_details
        WHERE org_id = %s
        ORDER BY start_date DESC
    """, (org_id,))
    activities = cur.fetchall()
    cur.close()

    return render_template(
        "organization/dashboard.html",
        activities = activities,
        now        = datetime.now(),
        **ctx,
    )


# ================================================================
# UPDATE PROFILE
# ================================================================
@org_bp.route("/profile/update", methods=["POST"])
@org_required
def update_profile():
    org_id         = session["user_id"]
    name           = request.form.get("name", "").strip()
    phone          = request.form.get("phone", "").strip()
    address        = request.form.get("address", "").strip()
    representative = request.form.get("representative", "").strip()

    if not name:
        flash("Organization name is required.", "error")
        return redirect("/organization/dashboard")

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE organization
        SET name=%s, phone=%s, address=%s, representative=%s
        WHERE org_id=%s
    """, (name, phone, address, representative, org_id))
    mysql.connection.commit()
    cur.close()

    flash("Profile updated successfully.", "success")
    return redirect("/organization/dashboard")


# ================================================================
# UPDATE PROFILE PICTURE
# ================================================================
@org_bp.route("/profile/picture", methods=["POST"])
@org_required
def update_picture():
    org_id = session["user_id"]

    if "picture" not in request.files:
        flash("No file selected.", "error")
        return redirect("/organization/dashboard")

    file = request.files["picture"]
    if file.filename == "":
        flash("No file selected.", "error")
        return redirect("/organization/dashboard")

    allowed = {"png", "jpg", "jpeg", "gif", "webp"}
    ext = file.filename.rsplit(".", 1)[-1].lower()
    if ext not in allowed:
        flash("Invalid file type. Use PNG, JPG, GIF or WebP.", "error")
        return redirect("/organization/dashboard")

    cur = mysql.connection.cursor()
    cur.execute("SELECT profile_picture FROM organization WHERE org_id=%s", (org_id,))
    old = cur.fetchone()
    if old and old[0]:
        old_path = os.path.join(
            current_app.config.get("UPLOAD_FOLDER", "static/uploads/avatars"), old[0]
        )
        if os.path.exists(old_path):
            os.remove(old_path)

    filename   = f"org_{org_id}_{uuid.uuid4().hex[:8]}.{ext}"
    upload_dir = current_app.config.get("UPLOAD_FOLDER", "static/uploads/avatars")
    os.makedirs(upload_dir, exist_ok=True)
    file.save(os.path.join(upload_dir, filename))

    cur.execute("UPDATE organization SET profile_picture=%s WHERE org_id=%s", (filename, org_id))
    mysql.connection.commit()
    cur.close()

    flash("Profile picture updated.", "success")
    return redirect("/organization/dashboard")


# ================================================================
# REMOVE PROFILE PICTURE
# ================================================================
@org_bp.route("/profile/remove_picture", methods=["POST"])
@org_required
def remove_picture():
    org_id = session["user_id"]
    cur = mysql.connection.cursor()
    cur.execute("SELECT profile_picture FROM organization WHERE org_id=%s", (org_id,))
    row = cur.fetchone()
    if row and row[0]:
        old_path = os.path.join(
            current_app.config.get("UPLOAD_FOLDER", "static/uploads/avatars"), row[0]
        )
        if os.path.exists(old_path):
            os.remove(old_path)
    cur.execute("UPDATE organization SET profile_picture=NULL WHERE org_id=%s", (org_id,))
    mysql.connection.commit()
    cur.close()
    flash("Profile picture removed.", "success")
    return redirect("/organization/dashboard")


# ================================================================
# CHANGE PASSWORD
# ================================================================
@org_bp.route("/profile/password", methods=["POST"])
@org_required
def change_password():
    org_id     = session["user_id"]
    current_pw = request.form.get("current_password", "")
    new_pw     = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")

    if not current_pw or not new_pw or not confirm_pw:
        flash("All password fields are required.", "error")
        return redirect("/organization/dashboard")
    if new_pw != confirm_pw:
        flash("New passwords do not match.", "error")
        return redirect("/organization/dashboard")
    if len(new_pw) < 8:
        flash("Password must be at least 8 characters.", "error")
        return redirect("/organization/dashboard")

    cur = mysql.connection.cursor()
    cur.execute("SELECT password FROM organization WHERE org_id=%s", (org_id,))
    row = cur.fetchone()

    if not row or not check_password_hash(row[0], current_pw):
        flash("Current password is incorrect.", "error")
        cur.close()
        return redirect("/organization/dashboard")

    cur.execute(
        "UPDATE organization SET password=%s WHERE org_id=%s",
        (generate_password_hash(new_pw), org_id)
    )
    mysql.connection.commit()
    cur.close()

    flash("Password changed successfully.", "success")
    return redirect("/organization/dashboard")


# ================================================================
# CREATE ACTIVITY  (with positions)
# ================================================================
@org_bp.route("/create_activity", methods=["POST"])
@org_required
def create_activity():
    org_id      = session["user_id"]
    name        = request.form["name"]
    type_       = request.form["type"]
    place       = request.form["place"]
    start       = request.form["start_date"]
    end         = request.form["end_date"]
    description = request.form.get("description", "")
    reg_open    = request.form.get("reg_open") or None
    reg_close   = request.form.get("reg_close") or None

    cur = mysql.connection.cursor()

    # 1️⃣ Insert Activity
    cur.execute("""
        INSERT INTO activity
        (name, type, place, start_date, end_date,
         org_id, description, reg_open, reg_close)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (name, type_, place, start, end,
          org_id, description, reg_open, reg_close))

    activity_id = cur.lastrowid

    titles = request.form.getlist("position_title[]")
    skills = request.form.getlist("position_skills[]")
    slots  = request.form.getlist("position_slots[]")

    for i, title in enumerate(titles):
        title = title.strip()
        if not title:
            continue

        req_skills = skills[i].strip() if i < len(skills) else ""
        num_slots  = int(slots[i]) if i < len(slots) and slots[i].isdigit() else 1

        # 2️⃣ Insert Position
        cur.execute("""
            INSERT INTO activity_position
            (activity_id, title, required_skills, slots)
            VALUES (%s,%s,%s,%s)
        """, (activity_id, title, req_skills, num_slots))

        position_id = cur.lastrowid

        # 3️⃣ Find Matching Volunteers
        req_list = [s.strip().lower() for s in req_skills.split(",") if s.strip()]

        cur.execute("""
            SELECT volunteer_id, email,
                   CONCAT(first_name, ' ', last_name), skills
            FROM volunteer
            WHERE skills IS NOT NULL AND skills != ''
        """)

        for vol_id, vol_email, vol_name, vol_skills_str in cur.fetchall():

            if not req_list:
                match = True
            else:
                vol_skills = [s.strip().lower()
                              for s in (vol_skills_str or "").split(",")
                              if s.strip()]
                match = all(r in vol_skills for r in req_list)

            if match:
                # 4️⃣ Insert Notification
                cur.execute("""
                    INSERT INTO notification
                    (volunteer_id, activity_id, position_id, message)
                    VALUES (%s,%s,%s,%s)
                """, (
                    vol_id,
                    activity_id,
                    position_id,
                    f"New position '{title}' for '{name}'. "
                    f"Skills: {req_skills or 'None'}. "
                    f"Closes: {reg_close or 'Open'}."
                ))

                send_notification_email(
                    vol_email, vol_name,
                    name, title,
                    reg_close or "Open"
                )

    mysql.connection.commit()
    cur.close()

    flash(f"Activity '{name}' created successfully!", "success")
    return redirect("/organization/dashboard")


# ================================================================
# VIEW / MANAGE VOLUNTEERS
# ================================================================
@org_bp.route("/volunteers/<int:activity_id>")
@org_required
def volunteers(activity_id):
    org_id = session["user_id"]
    ctx    = get_org_context(org_id)
    cur    = mysql.connection.cursor()

    cur.execute("""
        SELECT a.name, a.type, a.place, a.start_date, a.end_date,
               a.description, a.reg_open, a.reg_close
        FROM activity a WHERE a.activity_id = %s
    """, (activity_id,))
    activity = cur.fetchone()

    now             = datetime.now()
    is_reg_open     = bool(activity and activity[6] and activity[7]
                           and activity[6] <= now <= activity[7])
    is_reg_upcoming = bool(activity and activity[6] and now < activity[6])

    # Positions — compute filled count from volunteer_activity
    cur.execute("""
        SELECT ap.position_id, ap.title, ap.required_skills, ap.slots,
               COUNT(va.id) AS filled
        FROM activity_position ap
        LEFT JOIN volunteer_activity va
               ON va.position_id = ap.position_id
              AND va.activity_id  = ap.activity_id
              AND va.status != 'Rejected'
        WHERE ap.activity_id = %s
        GROUP BY ap.position_id
        ORDER BY ap.position_id
    """, (activity_id,))
    positions = cur.fetchall()
    # pos tuple: (position_id, title, required_skills, slots, filled)

    volunteers_by_position = {}
    for pos in positions:
        pos_id = pos[0]
        cur.execute("""
            SELECT va.id,
                   vol.first_name, vol.last_name,
                   vol.email, vol.phone, vol.skills,
                   va.attendance, va.performance_rating,
                   va.status, va.role
            FROM volunteer_activity va
            JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id
            WHERE va.activity_id = %s AND va.position_id = %s
            ORDER BY vol.first_name
        """, (activity_id, pos_id))
        rows = cur.fetchall()
        # Add computed display_status as 11th element
        volunteers_by_position[pos_id] = [
            r + (workflow_label(r[8], r[9]),) for r in rows
        ]

    # Unassigned (applied but not yet given a position)
    cur.execute("""
        SELECT va.id,
               vol.first_name, vol.last_name,
               vol.email, vol.phone, vol.skills,
               va.attendance, va.performance_rating,
               va.status, va.role,
               vol.volunteer_id
        FROM volunteer_activity va
        JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id
        WHERE va.activity_id = %s AND va.position_id IS NULL
        ORDER BY vol.first_name
    """, (activity_id,))
    unassigned_raw = cur.fetchall()
    # Raw: (va.id[0],fn[1],ln[2],email[3],phone[4],skills[5],att[6],rating[7],db_status[8],role[9],vol_id[10])
    # Insert display_status at [10], push volunteer_id to [11]
    unassigned = [r[:10] + (workflow_label(r[8], r[9]),) + (r[10],) for r in unassigned_raw]
    # Final: [0]=va.id [1]=fn [2]=ln [3]=email [4]=phone [5]=skills
    #        [6]=att [7]=rating [8]=db_status [9]=role [10]=display_status [11]=volunteer_id

    # Eligible volunteers per position (not yet applied)
    eligible_by_position = {}
    for pos in positions:
        pos_id     = pos[0]
        req_skills = [s.strip().lower() for s in (pos[2] or '').split(',') if s.strip()]

        cur.execute("""
            SELECT vol.volunteer_id, vol.first_name, vol.last_name,
                   vol.email, vol.skills
            FROM volunteer vol
            WHERE vol.volunteer_id NOT IN (
                SELECT volunteer_id FROM volunteer_activity
                WHERE activity_id = %s AND position_id = %s
                  AND status != 'rejected'
            )
        """, (activity_id, pos_id))
        all_available = cur.fetchall()

        matched = []
        for vol in all_available:
            vol_id, fn, ln, email, skills_str = vol
            vol_skills  = [s.strip().lower() for s in (skills_str or '').split(',') if s.strip()]
            # Partial match: "leadership" matches "leadership training" and vice versa
            match_count = sum(
                1 for r in req_skills
                if any(r in vs or vs in r for vs in vol_skills)
            )
            if not req_skills or match_count > 0:
                matched.append((vol_id, fn, ln, email, skills_str, match_count))
        matched.sort(key=lambda x: x[5], reverse=True)
        eligible_by_position[pos_id] = matched

    cur.close()
    return render_template(
        "organization/volunteers.html",
        activity               = activity,
        activity_id            = activity_id,
        positions              = positions,
        volunteers_by_position = volunteers_by_position,
        unassigned             = unassigned,
        eligible_by_position   = eligible_by_position,
        is_reg_open            = is_reg_open,
        is_reg_upcoming        = is_reg_upcoming,
        now                    = now,
        **ctx,
    )


# ================================================================
# UPDATE VOLUNTEER (attendance + rating)
# ================================================================
@org_bp.route("/update/<int:id>", methods=["POST"])
@org_required
def update(id):
    attendance = request.form.get("attendance", "0")
    rating     = request.form.get("rating") or None

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE volunteer_activity
        SET attendance=%s, performance_rating=%s
        WHERE id=%s
    """, (attendance, rating, id))
    mysql.connection.commit()
    cur.close()

    flash("Volunteer record updated.", "success")
    return redirect(request.referrer or "/organization/dashboard")


# ================================================================
# ASSIGN VOLUNTEER TO POSITION
# ================================================================
@org_bp.route("/volunteers/assign/<int:activity_id>/<int:position_id>/<int:volunteer_id>",
              methods=["POST"])
@org_required
def assign_volunteer(activity_id, position_id, volunteer_id):
    cur = mysql.connection.cursor()

    cur.execute("""
        SELECT id FROM volunteer_activity
        WHERE activity_id=%s AND volunteer_id=%s
    """, (activity_id, volunteer_id))
    existing = cur.fetchone()

    if existing:
        cur.execute("CALL sp_assign_volunteer(%s, %s)", (existing[0], position_id))
    else:
        cur.execute("""
            INSERT INTO volunteer_activity
                (activity_id, volunteer_id, position_id, role, status)
            VALUES (%s, %s, %s, 'Assigned', 'Assigned')
        """, (activity_id, volunteer_id, position_id))

    mysql.connection.commit()
    cur.close()

    flash("Volunteer assigned successfully.", "success")
    return redirect(request.referrer or f"/organization/volunteers/{activity_id}")


# ================================================================
# MANUAL ASSIGNMENT OVERRIDE
# ================================================================
@org_bp.route("/volunteers/assign_manual/<int:activity_id>/<int:position_id>",
              methods=["POST"])
@org_required
def assign_manual(activity_id, position_id):
    volunteer_id = request.form.get("volunteer_id")
    if not volunteer_id:
        flash("Please select a volunteer.", "error")
        return redirect(request.referrer or f"/organization/volunteers/{activity_id}")
    return redirect(url_for('organization.assign_volunteer',
                            activity_id=activity_id,
                            position_id=position_id,
                            volunteer_id=int(volunteer_id)))


# ================================================================
# REMOVE ASSIGNMENT (revert to applied)
# ================================================================
@org_bp.route("/volunteers/reassign/<int:va_id>", methods=["POST"])
@org_required
def reassign_volunteer(va_id):
    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE volunteer_activity
        SET position_id=NULL, role='', status='Pending'
        WHERE id=%s
    """, (va_id,))
    mysql.connection.commit()
    cur.close()

    flash("Assignment removed. Volunteer returned to applied.", "warning")
    return redirect(request.referrer or "/organization/dashboard")


# ================================================================
# SUBMIT ALL ASSIGNED VOLUNTEERS FOR APPROVAL
# role='assigned' → role='submitted'  (status stays 'pending')
# ================================================================
@org_bp.route("/assignments/submit/<int:activity_id>", methods=["POST"])
@org_required
def submit_assignments(activity_id):
    # Ownership check
    cur.execute("SELECT org_id FROM activity WHERE activity_id = %s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    cur.execute("""
        UPDATE volunteer_activity
        SET role = 'Submitted'
        WHERE activity_id = %s AND role = 'Assigned' AND status = 'Assigned'
    """, (activity_id,))
    affected = cur.rowcount
    mysql.connection.commit()
    cur.close()

    flash(f"{affected} assignment(s) submitted for approval.", "success")
    return redirect(request.referrer or f"/organization/volunteers/{activity_id}")


# ================================================================
# APPROVE SINGLE VOLUNTEER  (status → 'approved')
# ================================================================
@org_bp.route("/assignments/approve/<int:va_id>", methods=["POST"])
@org_required
def approve_volunteer(va_id):
    cur = mysql.connection.cursor()
    
    # Call the stored procedure
    cur.execute("CALL sp_approve_volunteer(%s)", (va_id,))
    
    mysql.connection.commit()
    cur.close()

    flash("Volunteer approved and notified.", "success")
    return redirect(request.referrer or "/organization/dashboard")


# ================================================================
# REJECT SINGLE VOLUNTEER  (status → 'rejected')
# ================================================================
@org_bp.route("/assignments/reject/<int:va_id>", methods=["POST"])
@org_required
def reject_volunteer(va_id):
    cur = mysql.connection.cursor()

    cur.execute("""
        SELECT va.activity_id, vol.email,
               CONCAT(vol.first_name,' ',vol.last_name),
               a.name, ap.title, vol.volunteer_id
        FROM volunteer_activity va
        JOIN volunteer vol  ON va.volunteer_id = vol.volunteer_id
        JOIN activity a     ON va.activity_id  = a.activity_id
        LEFT JOIN activity_position ap ON va.position_id = ap.position_id
        WHERE va.id = %s
    """, (va_id,))
    row = cur.fetchone()

    cur.execute("""
        UPDATE volunteer_activity SET status='Rejected', role=''
        WHERE id=%s
    """, (va_id,))

    if row:
        activity_id, vol_email, vol_name, act_name, pos_title, vol_id = row
        cur.execute(
            "INSERT INTO notification (volunteer_id, activity_id, position_id, message) "
            "SELECT %s, %s, position_id, %s FROM volunteer_activity WHERE id=%s",
            (vol_id, activity_id,
             f"Your application for '{pos_title or 'Volunteer'}' in '{act_name}' was not approved.",
             va_id)
        )
        send_approval_email(vol_email, vol_name, act_name, pos_title or "Volunteer", approved=False)

    mysql.connection.commit()
    cur.close()

    flash("Volunteer rejected and notified.", "warning")
    return redirect(request.referrer or "/organization/dashboard")


# ================================================================
# APPROVE ALL (role='submitted' AND status='pending')
# ================================================================
@org_bp.route("/assignments/approve_all/<int:activity_id>", methods=["POST"])
@org_required
def approve_all(activity_id):
    cur = mysql.connection.cursor()
    
    # Ownership check
    cur.execute("SELECT org_id, name FROM activity WHERE activity_id = %s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")
    
    act_name = act[1]

    cur.execute(
        "SELECT va.id, vol.email, CONCAT(vol.first_name, ' ', vol.last_name), "
        "ap.title, vol.volunteer_id, va.position_id "
        "FROM volunteer_activity va "
        "JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id "
        "LEFT JOIN activity_position ap ON va.position_id = ap.position_id "
        "WHERE va.activity_id = %s AND va.role = 'Submitted' AND va.status = 'Assigned'",
        (activity_id,)
    )
    rows = cur.fetchall()

    for va_id, vol_email, vol_name, pos_title, vol_id, pos_id in rows:
        cur.execute(
            "UPDATE volunteer_activity SET status='Approved', role='Approved' WHERE id=%s",
            (va_id,)
        )
        cur.execute(
            "INSERT INTO notification (volunteer_id, activity_id, position_id, message) "
            "VALUES (%s, %s, %s, %s)",
            (vol_id, activity_id, pos_id, f"Your application for '{pos_title or 'Volunteer'}' in '{act_name}' has been APPROVED!")
        )
        send_approval_email(vol_email, vol_name, act_name, pos_title or "Volunteer", approved=True)

    mysql.connection.commit()
    cur.close()

    flash(f"{len(rows)} volunteer(s) approved and notified.", "success")
    return redirect(request.referrer or f"/organization/volunteers/{activity_id}")


# ================================================================
# REJECT ALL (role='submitted' AND status='pending')
# ================================================================
@org_bp.route("/assignments/reject_all/<int:activity_id>", methods=["POST"])
@org_required
def reject_all(activity_id):
    cur = mysql.connection.cursor()

    # Ownership check
    cur.execute("SELECT org_id, name FROM activity WHERE activity_id = %s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    act_name = act[1]

    cur.execute(
        "SELECT va.id, vol.email, CONCAT(vol.first_name, ' ', vol.last_name), "
        "ap.title, vol.volunteer_id, va.position_id "
        "FROM volunteer_activity va "
        "JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id "
        "LEFT JOIN activity_position ap ON va.position_id = ap.position_id "
        "WHERE va.activity_id = %s AND va.role = 'Submitted' AND va.status = 'Assigned'",
        (activity_id,)
    )
    rows = cur.fetchall()

    for va_id, vol_email, vol_name, pos_title, vol_id, pos_id in rows:
        cur.execute(
            "UPDATE volunteer_activity SET status='Rejected', role='' WHERE id=%s",
            (va_id,)
        )
        cur.execute(
            "INSERT INTO notification (volunteer_id, activity_id, position_id, message) VALUES (%s, %s, %s, %s)",
            (vol_id, activity_id, pos_id, f"Your application for '{pos_title or 'Volunteer'}' in '{act_name}' was not approved.")
        )
        send_approval_email(vol_email, vol_name, act_name, pos_title or "Volunteer", approved=False)

    mysql.connection.commit()
    cur.close()

    flash(f"{len(rows)} volunteer(s) rejected and notified.", "warning")
    return redirect(request.referrer or f"/organization/volunteers/{activity_id}")



# ================================================================
# DELETE ACTIVITY
# Cascades to activity_position, volunteer_activity, notification
# via ON DELETE CASCADE in the schema.
# ================================================================
@org_bp.route("/activity/delete/<int:activity_id>", methods=["POST"])
@org_required
def delete_activity(activity_id):
    org_id = session["user_id"]
    cur    = mysql.connection.cursor()

    # Safety: verify this org owns the activity
    cur.execute(
        "SELECT name FROM activity WHERE activity_id=%s AND org_id=%s",
        (activity_id, org_id)
    )
    row = cur.fetchone()
    if not row:
        cur.close()
        flash("Activity not found or access denied.", "error")
        return redirect("/organization/dashboard")

    activity_name = row[0]

    # ON DELETE CASCADE handles positions, volunteer_activity, notifications
    cur.execute(
        "DELETE FROM activity WHERE activity_id=%s AND org_id=%s",
        (activity_id, org_id)
    )
    mysql.connection.commit()
    cur.close()

    flash(f"Activity \"{activity_name}\" has been deleted.", "success")
    return redirect("/organization/dashboard")

# ================================================================
# EDIT ACTIVITY
# ================================================================
@org_bp.route("/activity/edit/<int:activity_id>", methods=["POST"])
@org_required
def edit_activity(activity_id):
    org_id      = session["user_id"]
    name        = request.form.get("name", "").strip()
    type_       = request.form.get("type", "").strip()
    place       = request.form.get("place", "").strip()
    description = request.form.get("description", "").strip()
    start_date  = request.form.get("start_date") or None
    end_date    = request.form.get("end_date")   or None

    if not name or not type_ or not place or not start_date or not end_date:
        flash("Name, type, place, start date and end date are required.", "error")
        return redirect(url_for('organization.volunteers', activity_id=activity_id))

    reopen       = request.form.get("reopen_registration") == "1"
    reopen_from  = request.form.get("reopen_from")  or None
    reopen_until = request.form.get("reopen_until") or None

    if reopen and reopen_from and reopen_until:
        reg_open  = reopen_from
        reg_close = reopen_until
    else:
        reg_open  = request.form.get("reg_open")  or None
        reg_close = request.form.get("reg_close") or None

    cur = mysql.connection.cursor()
    cur.execute("SELECT org_id FROM activity WHERE activity_id=%s", (activity_id,))
    row = cur.fetchone()
    if not row or row[0] != org_id:
        cur.close()
        flash("Activity not found or access denied.", "error")
        return redirect("/organization/dashboard")

    cur.execute(
        "UPDATE activity SET name=%s, type=%s, place=%s, description=%s, "
        "start_date=%s, end_date=%s, reg_open=%s, reg_close=%s "
        "WHERE activity_id=%s AND org_id=%s",
        (name, type_, place, description, start_date, end_date, reg_open, reg_close, activity_id, org_id)
    )
    mysql.connection.commit()
    cur.close()

    if reopen and reopen_from and reopen_until:
        flash("Activity updated and registration reopened.", "success")
    else:
        flash("Activity updated successfully.", "success")

    return redirect(url_for('organization.volunteers', activity_id=activity_id))


# ================================================================
# CLOSE REGISTRATION EARLY
# ================================================================
@org_bp.route("/registration/close/<int:activity_id>", methods=["POST"])
@org_required
def close_registration(activity_id):
    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE activity SET reg_close = NOW()
        WHERE activity_id = %s AND org_id = %s
    """, (activity_id, session["user_id"]))
    mysql.connection.commit()
    cur.close()

    flash("Registration closed. Assignment workflow is now active.", "success")
    return redirect(url_for('organization.volunteers', activity_id=activity_id))


# ================================================================
# NOTIFY ALL ELIGIBLE FOR ALL POSITIONS
# ================================================================
@org_bp.route("/notify_all/<int:activity_id>", methods=["POST"])
@org_required
def notify_all(activity_id):
    cur = mysql.connection.cursor()

    # Ownership check
    cur.execute("SELECT org_id, name, reg_close FROM activity WHERE activity_id = %s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    act_name, reg_close = act[1], act[2]

    cur.execute(
        "SELECT ap.position_id, ap.title, ap.required_skills "
        "FROM activity_position ap WHERE ap.activity_id = %s",
        (activity_id,)
    )
    positions = cur.fetchall()

    total_notified = 0
    for pos_id, pos_title, req_skills_str in positions:
        req_list = [s.strip().lower() for s in (req_skills_str or '').split(',') if s.strip()]
        cur.execute(
            "SELECT volunteer_id, email, CONCAT(first_name, ' ', last_name), skills "
            "FROM volunteer WHERE skills IS NOT NULL AND skills != ''"
        )
        for vol_id, vol_email, vol_name, skills_str in cur.fetchall():
            vol_skills = [s.strip().lower() for s in (skills_str or '').split(',') if s.strip()]
            if not req_list or all(r in vol_skills for r in req_list):
                cur.execute(
                    "INSERT INTO notification (volunteer_id, activity_id, position_id, message) VALUES (%s, %s, %s, %s)",
                    (vol_id, activity_id, pos_id,
                     f"Position available: '{pos_title}' for '{act_name}'. Skills: {req_skills_str or 'None'}. Closes: {reg_close or 'Open'}.")
                )
                send_notification_email(vol_email, vol_name, act_name, pos_title, reg_close or "Open")
                total_notified += 1

    mysql.connection.commit()
    cur.close()

    flash(f"Sent {total_notified} notification(s) across all positions.", "success")
    return redirect(request.referrer or f"/organization/volunteers/{activity_id}")


# ================================================================
# NOTIFY FOR A SPECIFIC POSITION
# ================================================================
@org_bp.route("/notify/<int:activity_id>/<int:position_id>", methods=["POST"])
@org_required
def notify_position(activity_id, position_id):
    cur = mysql.connection.cursor()

    cur.execute("""
        SELECT ap.title, ap.required_skills, a.name, a.reg_close
        FROM activity_position ap
        JOIN activity a ON ap.activity_id = a.activity_id
        WHERE ap.position_id = %s
    """, (position_id,))
    pos = cur.fetchone()

    if not pos:
        flash("Position not found.", "error")
        return redirect(request.referrer)

    pos_title, req_skills_str, act_name, reg_close = pos
    req_list = [s.strip().lower() for s in (req_skills_str or '').split(',') if s.strip()]

    cur.execute("""
        SELECT volunteer_id, email,
               CONCAT(first_name,' ',last_name), skills
        FROM volunteer WHERE skills IS NOT NULL AND skills != ''
    """)
    notified = 0
    for vol_id, vol_email, vol_name, skills_str in cur.fetchall():
        vol_skills = [s.strip().lower() for s in (skills_str or '').split(',') if s.strip()]
        if not req_list or all(r in vol_skills for r in req_list):
            cur.execute("""
                INSERT INTO notification (volunteer_id, activity_id, position_id, message)
                VALUES (%s, %s, %s, %s)
            """, (vol_id, activity_id, position_id,
                  f"Reminder: '{pos_title}' in '{act_name}'. Closes: {reg_close or 'Open'}."))
            send_notification_email(vol_email, vol_name, act_name, pos_title, reg_close or "Open")
            notified += 1

    mysql.connection.commit()
    cur.close()

    flash(f"Notified {notified} eligible volunteer(s).", "success")
    return redirect(request.referrer)


# ════════════════════════════════════════════════════════════════
#  REST API ENDPOINTS
# ════════════════════════════════════════════════════════════════

@org_bp.route("/api/volunteers", methods=["GET"])
@org_required
def api_get_volunteers():
    activity_id = request.args.get("activity_id")
    if not activity_id:
        return jsonify({"error": "activity_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT va.id, vol.volunteer_id, vol.first_name, vol.last_name,
               vol.email, vol.skills, va.position_id, va.status, va.role,
               ap.title, va.attendance, va.performance_rating
        FROM volunteer_activity va
        JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id
        LEFT JOIN activity_position ap ON va.position_id = ap.position_id
        WHERE va.activity_id = %s
        ORDER BY vol.first_name
    """, (activity_id,))
    rows = cur.fetchall()
    cur.close()

    return jsonify({"volunteers": [{
        "id":             r[0],
        "volunteer_id":   r[1],
        "name":           f"{r[2]} {r[3]}",
        "email":          r[4],
        "skills":         r[5],
        "position_id":    r[6],
        "status":         r[7],
        "role":           r[8],
        "display_status": workflow_label(r[7], r[8]),
        "position_title": r[9],
        "attendance":     r[10],
        "rating":         r[11],
    } for r in rows], "count": len(rows)})


@org_bp.route("/api/volunteers/apply", methods=["POST"])
def api_apply():
    data         = request.get_json()
    volunteer_id = data.get("volunteer_id")
    activity_id  = data.get("activity_id")
    position_id  = data.get("position_id")

    if not all([volunteer_id, activity_id]):
        return jsonify({"error": "volunteer_id and activity_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("SELECT reg_open, reg_close FROM activity WHERE activity_id=%s", (activity_id,))
    act = cur.fetchone()
    now = datetime.now()
    if act and act[1] and now > act[1]:
        cur.close()
        return jsonify({"error": "Registration is closed"}), 403

    cur.execute("""
        SELECT id FROM volunteer_activity
        WHERE activity_id=%s AND volunteer_id=%s
    """, (activity_id, volunteer_id))
    if cur.fetchone():
        cur.close()
        return jsonify({"error": "Already applied"}), 409

    cur.execute("""
        INSERT INTO volunteer_activity
            (activity_id, volunteer_id, position_id, role, status)
        VALUES (%s, %s, %s, '', 'pending')
    """, (activity_id, volunteer_id, position_id))
    mysql.connection.commit()
    new_id = cur.lastrowid
    cur.close()

    return jsonify({"success": True, "id": new_id, "display_status": "Applied"}), 201


@org_bp.route("/api/registration/close", methods=["PATCH"])
@org_required
def api_close_registration():
    data = request.get_json()
    activity_id = data.get("activity_id")
    if not activity_id:
        return jsonify({"error": "activity_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE activity SET reg_close = NOW()
        WHERE activity_id=%s AND org_id=%s
    """, (activity_id, session["user_id"]))
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True})


@org_bp.route("/api/registration/status", methods=["GET"])
def api_registration_status():
    activity_id = request.args.get("activity_id")
    if not activity_id:
        return jsonify({"error": "activity_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("SELECT reg_open, reg_close FROM activity WHERE activity_id=%s", (activity_id,))
    row = cur.fetchone()
    cur.close()
    if not row:
        return jsonify({"error": "Not found"}), 404

    now    = datetime.now()
    status = "closed"
    if row[0] and row[1] and row[0] <= now <= row[1]:
        status = "open"
    elif row[0] and now < row[0]:
        status = "upcoming"

    return jsonify({
        "activity_id": activity_id,
        "reg_open":    row[0].isoformat() if row[0] else None,
        "reg_close":   row[1].isoformat() if row[1] else None,
        "status":      status,
    })


@org_bp.route("/api/volunteers/assign", methods=["POST"])
@org_required
def api_assign():
    data        = request.get_json()
    va_id       = data.get("va_id")
    position_id = data.get("position_id")
    if not all([va_id, position_id]):
        return jsonify({"error": "va_id and position_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE volunteer_activity
        SET position_id=%s, role='assigned', status='pending' WHERE id=%s
    """, (position_id, va_id))
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "display_status": "Assigned"})


@org_bp.route("/api/volunteers/suggestions", methods=["GET"])
@org_required
def api_suggestions():
    position_id = request.args.get("position_id")
    activity_id = request.args.get("activity_id")
    if not position_id:
        return jsonify({"error": "position_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("SELECT required_skills FROM activity_position WHERE position_id=%s", (position_id,))
    pos = cur.fetchone()
    if not pos:
        cur.close()
        return jsonify({"error": "Position not found"}), 404

    req_skills = [s.strip().lower() for s in (pos[0] or '').split(',') if s.strip()]

    cur.execute("""
        SELECT vol.volunteer_id, vol.first_name, vol.last_name, vol.email, vol.skills
        FROM volunteer vol
        WHERE vol.volunteer_id NOT IN (
            SELECT volunteer_id FROM volunteer_activity
            WHERE activity_id=%s AND status != 'rejected'
        ) AND vol.skills IS NOT NULL
    """, (activity_id or 0,))
    all_vols = cur.fetchall()
    cur.close()

    suggestions = []
    for vol in all_vols:
        vol_skills  = [s.strip().lower() for s in (vol[4] or '').split(',') if s.strip()]
        match_count = sum(1 for r in req_skills if r in vol_skills)
        if not req_skills or match_count > 0:
            suggestions.append({
                "volunteer_id":  vol[0],
                "name":          f"{vol[1]} {vol[2]}",
                "email":         vol[3],
                "skills":        vol[4],
                "match_score":   match_count,
                "match_percent": round(match_count / max(len(req_skills), 1) * 100),
            })
    suggestions.sort(key=lambda x: x["match_score"], reverse=True)
    return jsonify({"suggestions": suggestions, "count": len(suggestions)})


@org_bp.route("/api/volunteers/<int:vol_id>/assign", methods=["PATCH"])
@org_required
def api_patch_assign(vol_id):
    data        = request.get_json()
    position_id = data.get("position_id")
    display_status = data.get("display_status", "Assigned")
    # Map display → DB values
    status_map = {
        "Applied":           ("pending", ""),
        "Assigned":          ("pending", "assigned"),
        "Awaiting Approval": ("pending", "submitted"),
        "Approved":          ("approved", "submitted"),
        "Rejected":          ("rejected", ""),
    }
    if display_status not in status_map:
        return jsonify({"error": f"Unknown status: {display_status}"}), 400

    db_status, db_role = status_map[display_status]
    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE volunteer_activity
        SET position_id=%s, status=%s, role=%s WHERE id=%s
    """, (position_id, db_status, db_role, vol_id))
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "display_status": display_status})


@org_bp.route("/api/assignments/submit", methods=["POST"])
@org_required
def api_submit_assignments():
    data        = request.get_json()
    activity_id = data.get("activity_id")
    if not activity_id:
        return jsonify({"error": "activity_id required"}), 400

    cur = mysql.connection.cursor()
    cur.execute("""
        UPDATE volunteer_activity SET role='submitted'
        WHERE activity_id=%s AND role='assigned' AND status='pending'
    """, (activity_id,))
    affected = cur.rowcount
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "submitted": affected})


@org_bp.route("/api/assignments/approve", methods=["PATCH"])
@org_required
def api_approve():
    data        = request.get_json()
    va_ids      = data.get("va_ids")
    activity_id = data.get("activity_id")

    cur = mysql.connection.cursor()
    if va_ids and isinstance(va_ids, list):
        for va_id in va_ids:
            cur.execute("UPDATE volunteer_activity SET status='approved' WHERE id=%s", (va_id,))
        approved = len(va_ids)
    elif activity_id:
        cur.execute("""
            UPDATE volunteer_activity SET status='approved'
            WHERE activity_id=%s AND role='submitted' AND status='pending'
        """, (activity_id,))
        approved = cur.rowcount
    else:
        cur.close()
        return jsonify({"error": "va_ids or activity_id required"}), 400

    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "approved": approved})


@org_bp.route("/api/assignments/reject", methods=["PATCH"])
@org_required
def api_reject():
    data        = request.get_json()
    va_ids      = data.get("va_ids")
    activity_id = data.get("activity_id")

    cur = mysql.connection.cursor()
    if va_ids and isinstance(va_ids, list):
        for va_id in va_ids:
            cur.execute("UPDATE volunteer_activity SET status='rejected', role='' WHERE id=%s", (va_id,))
        rejected = len(va_ids)
    elif activity_id:
        cur.execute("""
            UPDATE volunteer_activity SET status='rejected', role=''
            WHERE activity_id=%s AND role='submitted' AND status='pending'
        """, (activity_id,))
        rejected = cur.rowcount
    else:
        cur.close()
        return jsonify({"error": "va_ids or activity_id required"}), 400

    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "rejected": rejected})


@org_bp.route("/api/notifications/send", methods=["POST"])
@org_required
def api_send_notification():
    data          = request.get_json()
    volunteer_ids = data.get("volunteer_ids", [])
    activity_id   = data.get("activity_id")
    position_id   = data.get("position_id")
    message       = data.get("message", "")

    if not volunteer_ids or not activity_id or not message:
        return jsonify({"error": "volunteer_ids, activity_id, and message required"}), 400

    cur = mysql.connection.cursor()
    for vol_id in volunteer_ids:
        cur.execute("""
            INSERT INTO notification (volunteer_id, activity_id, position_id, message)
            VALUES (%s, %s, %s, %s)
        """, (vol_id, activity_id, position_id, message))
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True, "sent": len(volunteer_ids)})


@org_bp.route("/api/volunteers/<int:vol_id>/notifications", methods=["GET"])
@org_required
def api_vol_notifications(vol_id):
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT n.notification_id, n.message, n.created_at, n.is_read,
               a.name AS activity_name
        FROM notification n
        LEFT JOIN activity a ON n.activity_id = a.activity_id
        WHERE n.volunteer_id = %s
        ORDER BY n.created_at DESC
    """, (vol_id,))
    rows = cur.fetchall()
    cur.close()

    return jsonify({"notifications": [{
        "id":            r[0],
        "message":       r[1],
        "created_at":    r[2].isoformat() if r[2] else None,
        "is_read":       bool(r[3]),
        "activity_name": r[4],
    } for r in rows], "count": len(rows)})


@org_bp.route("/api/dashboard/stats", methods=["GET"])
@org_required
def api_dashboard_stats():
    org_id = session["user_id"]
    now    = datetime.now()
    cur    = mysql.connection.cursor()

    cur.execute("SELECT COUNT(*) FROM activity WHERE org_id=%s", (org_id,))
    total_activities = cur.fetchone()[0]

    cur.execute("""
        SELECT COUNT(*) FROM activity
        WHERE org_id=%s AND reg_open <= %s AND reg_close >= %s
    """, (org_id, now, now))
    open_activities = cur.fetchone()[0]

    cur.execute("""
        SELECT
          SUM(CASE WHEN a.reg_close IS NULL OR %s <= a.reg_close THEN 1 ELSE 0 END),
          SUM(CASE WHEN a.reg_close < %s AND va.status='approved' THEN 1 ELSE 0 END)
        FROM volunteer_activity va
        JOIN activity a ON va.activity_id = a.activity_id
        WHERE a.org_id = %s
    """, (now, now, org_id))
    counts = cur.fetchone()

    cur.execute("""
        SELECT COUNT(DISTINCT ap.position_id)
        FROM activity_position ap
        JOIN activity a ON ap.activity_id = a.activity_id
        WHERE a.org_id = %s
    """, (org_id,))
    total_positions = cur.fetchone()[0]
    cur.close()

    return jsonify({
        "total_activities":   total_activities,
        "open_registrations": open_activities,
        "total_applied":      counts[0] or 0,
        "total_joined":       counts[1] or 0,
        "total_positions":    total_positions,
    })


@org_bp.route("/api/volunteer/dashboard/<int:vol_id>", methods=["GET"])
def api_volunteer_dashboard(vol_id):
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT va.id, a.activity_id, a.name, a.type, a.place,
               a.start_date, a.end_date, va.status, va.role,
               ap.title, va.attendance, va.performance_rating,
               a.reg_open, a.reg_close
        FROM volunteer_activity va
        JOIN activity a ON va.activity_id = a.activity_id
        LEFT JOIN activity_position ap ON va.position_id = ap.position_id
        WHERE va.volunteer_id = %s
        ORDER BY a.start_date DESC
    """, (vol_id,))
    applications = cur.fetchall()

    cur.execute("""
        SELECT notification_id, message, created_at, is_read
        FROM notification
        WHERE volunteer_id=%s AND (is_read=0 OR is_read IS NULL)
        ORDER BY created_at DESC LIMIT 20
    """, (vol_id,))
    notifs = cur.fetchall()
    cur.close()

    return jsonify({
        "volunteer_id": vol_id,
        "applications": [{
            "va_id":          r[0],
            "activity_id":    r[1],
            "name":           r[2],
            "type":           r[3],
            "place":          r[4],
            "start_date":     r[5].isoformat() if r[5] else None,
            "end_date":       r[6].isoformat() if r[6] else None,
            "display_status": workflow_label(r[7], r[8]),
            "position":       r[9],
            "attendance":     r[10],
            "rating":         r[11],
            "reg_open":       r[12].isoformat() if r[12] else None,
            "reg_close":      r[13].isoformat() if r[13] else None,
        } for r in applications],
        "unread_notifications": [{
            "id":         n[0],
            "message":    n[1],
            "created_at": n[2].isoformat() if n[2] else None,
        } for n in notifs],
        "unread_count": len(notifs),
    })


# ================================================================
# ATTENDANCE MANAGEMENT
# ================================================================

@org_bp.route("/attendance/<int:activity_id>")
@org_required
def attendance(activity_id):
    org_id = session["user_id"]
    ctx = get_org_context(org_id)
    cur = mysql.connection.cursor()
    
    # Check activity ownership
    cur.execute("SELECT name, place, start_date, end_date, work_completed FROM activity WHERE activity_id=%s AND org_id=%s", (activity_id, org_id))
    activity = cur.fetchone()
    if not activity:
        cur.close()
        flash("Activity not found.", "error")
        return redirect("/organization/dashboard")
    
    # Generate dates
    start_date, end_date = activity[2], activity[3]
    activity_dates = []
    if start_date and end_date:
        curr = start_date
        while curr <= end_date:
            activity_dates.append(curr)
            curr += timedelta(days=1)
    
    # Approved volunteers
    cur.execute("""
        SELECT vol.volunteer_id, vol.first_name, vol.last_name, vol.email, vol.phone, vol.gender, vol.skills, vol.profile_picture,
               ap.title, va.cert_status, va.id AS va_id
        FROM volunteer_activity va
        JOIN volunteer vol ON va.volunteer_id = vol.volunteer_id
        LEFT JOIN activity_position ap ON va.position_id = ap.position_id
        WHERE va.activity_id = %s AND va.status = 'Approved'
    """, (activity_id,))
    approved_volunteers = cur.fetchall()
    
    # Attendance records
    cur.execute(
    "SELECT volunteer_id, activity_date, status FROM attendance WHERE activity_id=%s",
    (activity_id,)
)
    att_rows = cur.fetchall()
    attendance_records = [{"volunteer_id": r[0], "date": r[1], "status": r[2]} for r in att_rows]
    
    cur.close()
    return render_template(
        "organization/attendance.html",
        activity_id=activity_id,
        activity=activity,
        activity_dates=activity_dates,
        approved_volunteers=approved_volunteers,
        attendance_records=attendance_records,
        work_completed=activity[4],
        **ctx
    )


@org_bp.route("/attendance/mark", methods=["POST"])
@org_required
def mark_attendance_ajax():
    volunteer_id = request.form.get("volunteer_id")
    date_str     = request.form.get("date")
    status       = request.form.get("status")
    activity_id  = request.form.get("activity_id")

    if not all([volunteer_id, date_str]):
        return jsonify({"success": False, "error": "Missing data"}), 400

    cur = mysql.connection.cursor()
    
    if not activity_id:
        cur.execute("SELECT activity_id FROM volunteer_activity WHERE volunteer_id=%s AND status='Approved' LIMIT 1", (volunteer_id,))
        row = cur.fetchone()
        if row: activity_id = row[0]

    if not activity_id:
        cur.close()
        return jsonify({"success": False, "error": "Activity ID not found"}), 400

    cur.execute("SELECT org_id FROM activity WHERE activity_id=%s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        return jsonify({"success": False, "error": "Unauthorized"}), 403

    if status:
        cur.execute("""
    INSERT INTO attendance (volunteer_id, activity_id, activity_date, status)
    VALUES (%s, %s, %s, %s)
    ON DUPLICATE KEY UPDATE status=%s
""", (volunteer_id, activity_id, date_str, status, status))
    else:
        cur.execute("DELETE FROM attendance WHERE volunteer_id=%s AND activity_id=%s AND activity_date=%s",
            (volunteer_id, activity_id, date_str))
        
    mysql.connection.commit()
    cur.close()
    return jsonify({"success": True})


@org_bp.route("/attendance/save/<int:activity_id>/<date_str>", methods=["POST"])
@org_required
def save_attendance(activity_id, date_str):
    cur = mysql.connection.cursor()
    cur.execute("SELECT org_id FROM activity WHERE activity_id=%s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != session["user_id"]:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    cur.execute("SELECT volunteer_id FROM volunteer_activity WHERE activity_id=%s AND status='Approved'", (activity_id,))
    volunteers = cur.fetchall()
    
    for vol in volunteers:
        vol_id = vol[0]
        status = request.form.get(f"att_{vol_id}")
        if status:
            cur.execute("""
                INSERT INTO attendance (volunteer_id, activity_id, activity_date, status)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE status=%s
            """, (vol_id, activity_id, date_str, status, status))
        else:
            cur.execute("DELETE FROM attendance WHERE volunteer_id=%s AND activity_id=%s AND activity_date=%s",
                    (vol_id, activity_id, date_str))
            
    mysql.connection.commit()
    cur.close()
    flash(f"Attendance for {date_str} saved.", "success")
    return redirect(url_for('organization.attendance', activity_id=activity_id))


@org_bp.route("/activity/complete/<int:activity_id>", methods=["POST"])
@org_required
def complete_activity(activity_id):
    org_id = session["user_id"]
    cur = mysql.connection.cursor()
    cur.execute("UPDATE activity SET work_completed=TRUE WHERE activity_id=%s AND org_id=%s", (activity_id, org_id))
    mysql.connection.commit()
    cur.close()
    flash("Activity marked as completed. You can now issue certificates.", "success")
    return redirect(url_for('organization.attendance', activity_id=activity_id))


@org_bp.route("/certificate/issue/<int:vol_id>/<int:activity_id>", methods=["POST"])
@org_required
def issue_certificate(vol_id, activity_id):
    org_id = session["user_id"]
    cur = mysql.connection.cursor()
    cur.execute("SELECT org_id, name FROM activity WHERE activity_id=%s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != org_id:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    cur.execute("""
    UPDATE volunteer_activity 
    SET cert_status='Issued'
    WHERE volunteer_id=%s AND activity_id=%s
""", (vol_id, activity_id))
    
    cur.execute("""
        INSERT INTO notification (volunteer_id, activity_id, message)
        VALUES (%s, %s, %s)
    """, (vol_id, activity_id, f"Your certificate for '{act[1]}' has been issued! You can download it from your dashboard."))
    
    mysql.connection.commit()
    cur.close()
    flash("Certificate issued successfully.", "success")
    return redirect(url_for('organization.attendance', activity_id=activity_id))


@org_bp.route("/certificate/deny/<int:vol_id>/<int:activity_id>", methods=["POST"])
@org_required
def deny_certificate(vol_id, activity_id):
    org_id = session["user_id"]
    cur = mysql.connection.cursor()
    cur.execute("SELECT org_id FROM activity WHERE activity_id=%s", (activity_id,))
    act = cur.fetchone()
    if not act or act[0] != org_id:
        cur.close()
        flash("Unauthorized.", "error")
        return redirect("/organization/dashboard")

    cur.execute("""
        UPDATE volunteer_activity 
        SET cert_status='Rejected'
        WHERE volunteer_id=%s AND activity_id=%s
    """, (vol_id, activity_id))
    mysql.connection.commit()
    cur.close()
    flash("Certificate denied.", "warning")
    return redirect(url_for('organization.attendance', activity_id=activity_id))