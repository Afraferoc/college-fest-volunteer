# ================================================================
# volunteer_routes.py
# Register as:  app.register_blueprint(volunteer_bp)
# ================================================================

import os
import uuid
import math
import datetime
from io import BytesIO
from functools import wraps

from flask import (
    Blueprint, render_template, request,
    redirect, url_for, session, flash, current_app, send_file
)
from werkzeug.security import generate_password_hash, check_password_hash

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from db import mysql


# ================================================================
# FONT REGISTRATION  (called once at first certificate request)
# Falls back to built-in Helvetica/Times if fonts are missing.
# ================================================================
_FONTS_REGISTERED = False

def _register_fonts():
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    base = '/usr/share/fonts/truetype/google-fonts'
    pairs = [
        ('Lora',          f'{base}/Lora-Variable.ttf'),
        ('LoraItalic',    f'{base}/Lora-Italic-Variable.ttf'),
        ('Poppins',       f'{base}/Poppins-Regular.ttf'),
        ('PoppinsBold',   f'{base}/Poppins-Bold.ttf'),
        ('PoppinsLight',  f'{base}/Poppins-Light.ttf'),
        ('PoppinsMedium', f'{base}/Poppins-Medium.ttf'),
    ]
    for name, path in pairs:
        try:
            pdfmetrics.registerFont(TTFont(name, path))
        except Exception:
            pass
    _FONTS_REGISTERED = True


def _font(name, fallback='Helvetica'):
    """Return font name if registered, else fallback."""
    try:
        pdfmetrics.getFont(name)
        return name
    except Exception:
        return fallback


# ================================================================
# BLUEPRINT
# ================================================================
volunteer_bp = Blueprint('volunteer', __name__, url_prefix='/volunteer')

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}


# ================================================================
# AUTH GUARD
# ================================================================
def volunteer_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'volunteer_id' not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated


# ================================================================
# LOGIN
# ================================================================
@volunteer_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email    = request.form.get('email')
        password = request.form.get('password')

        cur = mysql.connection.cursor()
        cur.execute(
            "SELECT volunteer_id, password FROM volunteer WHERE email=%s",
            (email,)
        )
        user = cur.fetchone()
        cur.close()

        if not user or not check_password_hash(user[1], password):
            flash("Invalid email or password.", "error")
            return redirect(url_for('volunteer.login'))

        session['volunteer_id'] = user[0]
        flash("Login successful!", "success")
        return redirect(url_for('volunteer.dashboard'))

    return render_template('login.html')


# ================================================================
# DASHBOARD
# ================================================================
@volunteer_bp.route('/dashboard')
@volunteer_required
def dashboard():
    vid = session['volunteer_id']
    cur = mysql.connection.cursor()

    # ── Volunteer info ──────────────────────────────────────────
    cur.execute("""
        SELECT first_name, last_name, email, phone, gender,
               skills, profile_picture
        FROM volunteer
        WHERE volunteer_id = %s
    """, (vid,))
    vol = cur.fetchone()

    first_name, last_name, email, phone, gender, skills_str, profile_picture = vol

    volunteer_skills = [s.strip() for s in (skills_str or '').split(',') if s.strip()]
    skills_count     = len(volunteer_skills)

    # ── Available activities (open registration, not yet joined) ─
    cur.execute("""
        SELECT activity_id, name, type, start_date, required_skills
        FROM activity
        WHERE activity_id NOT IN (
            SELECT activity_id FROM volunteer_activity
            WHERE volunteer_id = %s
        )
        AND (reg_open  IS NULL OR reg_open  <= NOW())
        AND (reg_close IS NULL OR reg_close >= NOW())
        ORDER BY start_date
    """, (vid,))
    raw_activities = cur.fetchall()

    activities = []
    for act in raw_activities:
        act_id, name, atype, start_date, req_skills_str = act
        req_skills = [s.strip() for s in (req_skills_str or '').split(',') if s.strip()]
        missing    = [s for s in req_skills if s not in volunteer_skills]
        eligible   = (skills_count >= 2) and (not req_skills or not missing)
        activities.append({
            'id':         act_id,
            'name':       name,
            'type':       atype,
            'date':       start_date,
            'req_skills': req_skills,
            'eligible':   eligible,
            'missing':    missing,
        })

    # ── Joined activities ───────────────────────────────────────
    # Index contract for dashboard.html JS openActivityModal():
    #   j[0]  = activity_id        (certificate URL)
    #   j[1]  = activity name
    #   j[2]  = start_date
    #   j[3]  = role
    #   j[4]  = attendance         (bool/None — legacy)
    #   j[5]  = performance_rating
    #   j[6]  = status
    #   j[7]  = position title
    #   j[8]  = application_id     (accept / decline)
    #   j[9]  = work_completed     (bool)
    #   j[10] = cert_status        ('Issued' / 'Denied' / 'Pending')
    #   j[11] = total_dates        (int)
    #   j[12] = present_days       (int)
    cur.execute("""
        SELECT
            activity_id,
            activity_name,
            start_date,
            status,
            NULL AS attendance,
            performance_rating,
            status AS db_status,
            position_title,
            application_id,
            work_completed,
            cert_status,
            DATEDIFF(end_date, start_date) + 1 AS total_dates,
            (SELECT COUNT(*) FROM attendance att 
             WHERE att.activity_id = vva.activity_id 
               AND att.volunteer_id = vva.volunteer_id 
               AND att.status = 'Present') AS present_days
        FROM v_volunteer_applications vva
        WHERE volunteer_id = %s
        ORDER BY start_date DESC
    """, (vid,))
    joined = cur.fetchall()
    cur.close()

    return render_template(
        'volunteer/dashboard.html',
        activities       = activities,
        joined           = joined,
        volunteer_skills = volunteer_skills,
        skills_count     = skills_count,
        first_name       = first_name,
        last_name        = last_name,
        email            = email,
        phone            = phone or '',
        gender           = gender or '',
        profile_picture  = profile_picture,
    )


# ================================================================
# UPDATE SKILLS
# ================================================================
@volunteer_bp.route('/skills/update', methods=['POST'])
@volunteer_required
def update_skills():
    vid = session['volunteer_id']
    raw = request.form.get('skills', '')

    skills_list = list(dict.fromkeys(
        s.strip().title() for s in raw.split(',') if s.strip()
    ))
    skills_str = ', '.join(skills_list)

    cur = mysql.connection.cursor()
    cur.execute("UPDATE volunteer SET skills=%s WHERE volunteer_id=%s", (skills_str, vid))
    mysql.connection.commit()
    cur.close()

    if len(skills_list) < 2:
        flash('Skills saved! Add at least 2 skills to join activities.', 'warning')
    else:
        flash(f'{len(skills_list)} skills saved successfully!', 'success')

    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# UPDATE PROFILE PICTURE
# ================================================================
@volunteer_bp.route('/profile/picture', methods=['POST'])
@volunteer_required
def update_picture():
    vid  = session['volunteer_id']
    file = request.files.get('profile_picture')

    if not file or file.filename == '':
        flash('No file selected.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    ext = file.filename.rsplit('.', 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        flash('Invalid file type. Use PNG, JPG, GIF or WebP.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    filename = f"avatar_{vid}_{uuid.uuid4().hex[:8]}.{ext}"
    filepath = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)

    cur = mysql.connection.cursor()
    cur.execute("SELECT profile_picture FROM volunteer WHERE volunteer_id=%s", (vid,))
    old = cur.fetchone()
    if old and old[0]:
        old_path = os.path.join(current_app.config['UPLOAD_FOLDER'], old[0])
        if os.path.exists(old_path):
            os.remove(old_path)

    file.save(filepath)
    cur.execute(
        "UPDATE volunteer SET profile_picture=%s WHERE volunteer_id=%s",
        (filename, vid)
    )
    mysql.connection.commit()
    cur.close()

    flash('Profile picture updated successfully!', 'success')
    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# CHANGE PASSWORD
# ================================================================
@volunteer_bp.route('/profile/password', methods=['POST'])
@volunteer_required
def change_password():
    vid        = session['volunteer_id']
    current_pw = request.form.get('current_password', '').strip()
    new_pw     = request.form.get('new_password',     '').strip()
    confirm_pw = request.form.get('confirm_password', '').strip()

    if not current_pw or not new_pw or not confirm_pw:
        flash('All password fields are required.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    if new_pw != confirm_pw:
        flash('Passwords do not match.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    if len(new_pw) < 8:
        flash('Password must be at least 8 characters.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    cur = mysql.connection.cursor()
    cur.execute("SELECT password FROM volunteer WHERE volunteer_id=%s", (vid,))
    stored = cur.fetchone()[0]

    if not check_password_hash(stored, current_pw):
        flash('Current password is incorrect.', 'error')
        cur.close()
        return redirect(url_for('volunteer.dashboard'))

    cur.execute(
        "UPDATE volunteer SET password=%s WHERE volunteer_id=%s",
        (generate_password_hash(new_pw), vid)
    )
    mysql.connection.commit()
    cur.close()

    flash('Password changed successfully!', 'success')
    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# JOIN ACTIVITY
# ================================================================
@volunteer_bp.route('/join/<int:activity_id>')
@volunteer_required
def join_activity(activity_id):
    vid = session['volunteer_id']
    cur = mysql.connection.cursor()

    cur.execute("SELECT skills FROM volunteer WHERE volunteer_id=%s", (vid,))
    volunteer_skills = [
        s.strip() for s in (cur.fetchone()[0] or '').split(',') if s.strip()
    ]

    if len(volunteer_skills) < 2:
        flash('Add at least 2 skills before joining.', 'error')
        cur.close()
        return redirect(url_for('volunteer.dashboard'))

    cur.execute("""
        SELECT required_skills FROM activity
        WHERE activity_id = %s
        AND (reg_open  IS NULL OR reg_open  <= NOW())
        AND (reg_close IS NULL OR reg_close >= NOW())
    """, (activity_id,))
    act_row = cur.fetchone()

    if not act_row:
        flash('Activity not found or registration is currently closed.', 'error')
        cur.close()
        return redirect(url_for('volunteer.dashboard'))

    req_skills = [s.strip() for s in (act_row[0] or '').split(',') if s.strip()]
    missing    = [s for s in req_skills if s not in volunteer_skills]

    if missing:
        flash(f'Missing required skills: {", ".join(missing)}.', 'error')
        cur.close()
        return redirect(url_for('volunteer.dashboard'))

    try:
        cur.execute("""
            INSERT INTO volunteer_activity
                (volunteer_id, activity_id, status, role, attendance)
            VALUES (%s, %s, 'Applied', '', FALSE)
        """, (vid, activity_id))
        mysql.connection.commit()
        flash('Successfully joined the activity!', 'success')
    except Exception:
        mysql.connection.rollback()
        flash('You have already joined this activity.', 'warning')

    cur.close()
    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# ACCEPT ASSIGNMENT  —  Assigned / Awaiting Approval → Approved
# ================================================================
@volunteer_bp.route('/assignment/<int:va_id>/accept', methods=['POST'])
@volunteer_required
def accept_assignment(va_id):
    vid = session['volunteer_id']
    cur = mysql.connection.cursor()

    cur.execute("""
        UPDATE volunteer_activity
        SET status = 'Approved'
        WHERE id = %s
          AND volunteer_id = %s
          AND status IN ('Assigned', 'Awaiting Approval')
    """, (va_id, vid))
    affected = cur.rowcount
    mysql.connection.commit()
    cur.close()

    flash(
        'Assignment accepted!' if affected
        else 'Assignment not found or already actioned.',
        'success' if affected else 'warning'
    )
    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# DECLINE ASSIGNMENT  —  resets to Applied, clears position
# ================================================================
@volunteer_bp.route('/assignment/<int:va_id>/decline', methods=['POST'])
@volunteer_required
def decline_assignment(va_id):
    vid = session['volunteer_id']
    cur = mysql.connection.cursor()

    cur.execute("""
        UPDATE volunteer_activity
        SET status      = 'Applied',
            position_id = NULL,
            role        = ''
        WHERE id = %s
          AND volunteer_id = %s
          AND status IN ('Assigned', 'Awaiting Approval')
    """, (va_id, vid))
    affected = cur.rowcount
    mysql.connection.commit()
    cur.close()

    flash(
        'Assignment declined. You remain applied to the activity.' if affected
        else 'Assignment not found or already actioned.',
        'warning'
    )
    return redirect(url_for('volunteer.dashboard'))


# ================================================================
# CERTIFICATE
# Gated on cert_status = 'issued' in volunteer_activity.
# Falls back gracefully if cert is not yet issued.
# ================================================================
@volunteer_bp.route('/certificate/<int:activity_id>')
@volunteer_required
def generate_certificate(activity_id):
    _register_fonts()

    vid = session['volunteer_id']
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT
            a.name,
            v.first_name,
            v.last_name,
            a.start_date,
            a.end_date,
            va.performance_rating,
            ap.title          AS position_title,
            o.name            AS org_name,
            o.email           AS org_email,
            o.phone           AS org_phone,
            o.address         AS org_address,
            o.representative  AS org_rep,
            o.profile_picture AS org_logo,
            va.id             AS va_id,
            va.cert_status
        FROM volunteer_activity va
        JOIN activity              a  ON va.activity_id  = a.activity_id
        JOIN volunteer             v  ON va.volunteer_id = v.volunteer_id
        LEFT JOIN activity_position ap ON va.position_id  = ap.position_id
        LEFT JOIN organization      o  ON a.org_id        = o.org_id
        WHERE va.volunteer_id = %s
          AND va.activity_id  = %s
    """, (vid, activity_id))
    row = cur.fetchone()
    cur.close()

    if not row:
        flash("Activity record not found.", "error")
        return redirect(url_for('volunteer.dashboard'))

    (act_name, first_name, last_name, start_date, end_date,
     rating, position, org_name, org_email, org_phone,
     org_address, org_rep, org_logo, va_id, cert_status) = row

    # ── Certificate access gate ──────────────────────────────────
    if cert_status != 'Issued':
        flash("Your certificate has not been issued yet. "
              "Please wait for the organizer to approve it.", "warning")
        return redirect(url_for('volunteer.dashboard'))

    # ── Data prep ────────────────────────────────────────────────
    full_name   = f"{first_name} {last_name}"
    org_name    = org_name    or "VolunteerHub"
    org_rep     = org_rep     or "Programme Director"
    org_email   = org_email   or ""
    org_phone   = org_phone   or ""
    org_address = org_address or ""

    def fmt_date(d):
        if not d:
            return "N/A"
        return d.strftime('%d %b %Y') if hasattr(d, 'strftime') else str(d)

    cert_id    = f"VH-{datetime.date.today().year}-{activity_id:04d}-{va_id:04d}"
    today_str  = datetime.date.today().strftime('%d %B %Y')
    date_range = f"{fmt_date(start_date)} – {fmt_date(end_date)}"
    rating_text = f"{int(rating)} / 5" if rating else "N/A"
    pos_text    = (position or "Volunteer")[:30]

    # ── Org logo path ────────────────────────────────────────────
    logo_path = None
    if org_logo:
        cand = os.path.join(os.getcwd(), 'static', 'uploads', 'avatars', org_logo)
        if os.path.exists(cand):
            logo_path = cand

    # ── Font aliases ─────────────────────────────────────────────
    FS  = _font('Lora',          'Times-Roman')
    FSI = _font('LoraItalic',    'Times-Italic')
    FB  = _font('PoppinsBold',   'Helvetica-Bold')
    FL  = _font('PoppinsLight',  'Helvetica')
    FM  = _font('PoppinsMedium', 'Helvetica')

    # ── Palette ──────────────────────────────────────────────────
    BG       = colors.HexColor('#FDFCF8')
    WHITE    = colors.HexColor('#FFFFFF')
    GOLD     = colors.HexColor('#C9A84C')
    GOLD_D   = colors.HexColor('#8B6210')
    GOLD_M   = colors.HexColor('#B8860B')
    NAVY     = colors.HexColor('#0F1F3D')
    INK      = colors.HexColor('#1C1C3A')
    INK2     = colors.HexColor('#3A3A5C')
    MUTED    = colors.HexColor('#7A7A9A')
    CREAM    = colors.HexColor('#F4EDD8')
    CREAM_BD = colors.HexColor('#D6C49A')
    DIV      = colors.HexColor('#D8C898')

    # ── Canvas ───────────────────────────────────────────────────
    buf = BytesIO()
    W, H = landscape(A4)
    c = canvas.Canvas(buf, pagesize=landscape(A4))
    CX = W / 2
    M  = 20
    MI = M + 7

    # ── Background: warm paper + gold side glow bands ────────────
    c.setFillColor(BG)
    c.rect(0, 0, W, H, fill=1, stroke=0)
    for i in range(40):
        a = max(0.04 - i * 0.001, 0.003)
        c.setFillColor(GOLD)
        c.setFillAlpha(a)
        c.rect(0,      0, 38 - i, H, fill=1, stroke=0)
        c.rect(W-38+i, 0, 38 - i, H, fill=1, stroke=0)
    c.setFillAlpha(1)

    # ── Triple border ────────────────────────────────────────────
    c.setStrokeColor(GOLD);   c.setLineWidth(2.8)
    c.rect(M,    M,    W-2*M,       H-2*M,       fill=0, stroke=1)
    c.setStrokeColor(GOLD_M); c.setLineWidth(0.7)
    c.rect(MI,   MI,   W-2*MI,      H-2*MI,      fill=0, stroke=1)
    c.setStrokeColor(DIV);    c.setLineWidth(0.3)
    c.rect(MI+4, MI+4, W-2*(MI+4),  H-2*(MI+4),  fill=0, stroke=1)

    # ── Corner ornaments ─────────────────────────────────────────
    def ornament(ox, oy, sx=1, sy=1):
        c.saveState()
        c.translate(ox, oy)
        c.scale(sx, sy)
        c.setStrokeColor(GOLD); c.setLineWidth(1.4)
        c.line(0, 0, 42, 0); c.line(0, 0, 0, 42)
        c.setLineWidth(0.6)
        c.line(5, 5, 30, 5); c.line(5, 5, 5, 30)
        c.setLineWidth(0.3)
        c.line(8, 8, 22, 8); c.line(8, 8, 8, 22)
        c.setFillColor(GOLD);   c.circle(18, 18, 4.0, fill=1, stroke=0)
        c.setFillColor(GOLD_M); c.circle(18, 18, 2.2, fill=1, stroke=0)
        c.setFillColor(WHITE);  c.circle(18, 18, 0.9, fill=1, stroke=0)
        c.setFillColor(GOLD); c.setFillAlpha(0.25)
        for ang in range(0, 360, 60):
            a = math.radians(ang)
            c.circle(18 + 6*math.cos(a), 18 + 6*math.sin(a), 1.5, fill=1, stroke=0)
        c.setFillAlpha(1)
        c.restoreState()

    ornament(M+2,   M+2)
    ornament(W-M-2, M+2,   sx=-1)
    ornament(M+2,   H-M-2, sy=-1)
    ornament(W-M-2, H-M-2, sx=-1, sy=-1)

    # ── Fixed vertical anchors ───────────────────────────────────
    HDR_H       = 80
    HDR_Y       = H - MI - HDR_H
    BODY_TOP    = HDR_Y - 8
    FOOTER_BOT  = MI + 2
    FOOTER_LINE = FOOTER_BOT + 18
    SR          = 30
    SEAL_CY     = FOOTER_LINE + 8 + SR
    SEAL_TOP    = SEAL_CY + SR
    BOX_H       = 40
    BOX_BOT     = SEAL_TOP + 10
    BOX_TOP     = BOX_BOT + BOX_H
    BODY_BOT    = BOX_TOP + 10

    # ── Header ───────────────────────────────────────────────────
    c.setFillColor(WHITE)
    c.rect(MI+1, HDR_Y, W-2*(MI+1), HDR_H, fill=1, stroke=0)
    c.setFillColor(NAVY)
    c.rect(MI+1, H-MI-5, W-2*(MI+1), 5, fill=1, stroke=0)
    c.setStrokeColor(GOLD); c.setLineWidth(1.1)
    c.line(MI+18, HDR_Y - 0.5, W-MI-18, HDR_Y - 0.5)

    LOGO_R  = 22
    LOGO_CY = HDR_Y + HDR_H - 12 - LOGO_R
    logo_drawn = False

    if logo_path:
        try:
            c.drawImage(logo_path, CX - LOGO_R, LOGO_CY - LOGO_R,
                        width=LOGO_R*2, height=LOGO_R*2,
                        preserveAspectRatio=True, mask='auto')
            logo_drawn = True
        except Exception:
            pass

    if not logo_drawn:
        for r in range(30, 20, -1):
            a = 0.06 * (30 - r) / 10
            c.setStrokeColor(GOLD); c.setStrokeAlpha(a); c.setLineWidth(1)
            c.circle(CX, LOGO_CY, r, fill=0, stroke=1)
        c.setStrokeAlpha(1)
        c.setFillColor(NAVY); c.circle(CX, LOGO_CY, LOGO_R, fill=1, stroke=0)
        c.setStrokeColor(GOLD); c.setLineWidth(1)
        c.circle(CX, LOGO_CY, LOGO_R, fill=0, stroke=1)
        initials = ''.join(w[0].upper() for w in org_name.split() if w)[:2]
        c.setFillColor(GOLD); c.setFont(FS, 14)
        c.drawCentredString(CX, LOGO_CY - 4, initials)

    ORG_NY = LOGO_CY - LOGO_R - 8
    c.setFillColor(INK); c.setFont(FB, 11)
    c.drawCentredString(CX, ORG_NY, org_name.upper())
    contact_parts = [p for p in [org_address, org_email, org_phone] if p]
    if contact_parts:
        c.setFont(FL, 7); c.setFillColor(MUTED)
        c.drawCentredString(CX, ORG_NY - 11, "  ·  ".join(contact_parts)[:90])

    # ── Footer ───────────────────────────────────────────────────
    c.setStrokeColor(DIV); c.setLineWidth(0.5)
    c.line(MI+22, FOOTER_LINE, W-MI-22, FOOTER_LINE)
    c.setFillColor(MUTED); c.setFont(FL, 6.5)
    c.drawString(MI+28,    FOOTER_BOT+4, f"Certificate ID: {cert_id}")
    c.drawCentredString(CX, FOOTER_BOT+4, f"Issued on: {today_str}")
    c.drawRightString(W-MI-28, FOOTER_BOT+4, "volunteerhub.example.com/verify")

    # ── Detail boxes ─────────────────────────────────────────────
    BOX_W = 152; BOX_GAP = 9
    box_details = [
        ("Position",   pos_text),
        ("Duration",   date_range),
        ("Attendance", "✓  Present"),
        ("Rating",     rating_text),
    ]
    total_bw = len(box_details)*BOX_W + (len(box_details)-1)*BOX_GAP
    bx0 = (W - total_bw) / 2

    for i, (lbl, val) in enumerate(box_details):
        bx = bx0 + i * (BOX_W + BOX_GAP)
        c.setFillColor(GOLD_M); c.setFillAlpha(0.08)
        c.roundRect(bx+2, BOX_BOT-2, BOX_W, BOX_H, 5, fill=1, stroke=0)
        c.setFillAlpha(1)
        c.setFillColor(CREAM); c.setStrokeColor(CREAM_BD); c.setLineWidth(0.7)
        c.roundRect(bx, BOX_BOT, BOX_W, BOX_H, 5, fill=1, stroke=1)
        c.setFillColor(GOLD); c.setFillAlpha(0.8)
        c.roundRect(bx, BOX_BOT, 4, BOX_H, 3, fill=1, stroke=0)
        c.setFillAlpha(1)
        c.setFillColor(GOLD_D); c.setFont(FB, 6.5)
        c.drawString(bx+10, BOX_BOT+BOX_H-13, lbl.upper())
        c.setFillColor(INK); c.setFont(FM, 9)
        c.drawString(bx+10, BOX_BOT+9, val[:28])

    # ── Digital seal ─────────────────────────────────────────────
    SEAL_CX = CX
    for r in range(SR+14, SR+1, -2):
        a = 0.015 * (r - SR) / 14
        c.setFillColor(GOLD); c.setFillAlpha(a)
        c.circle(SEAL_CX, SEAL_CY, r, fill=1, stroke=0)
    c.setFillAlpha(1)
    c.setFillColor(NAVY);  c.circle(SEAL_CX, SEAL_CY, SR, fill=1, stroke=0)
    c.setStrokeColor(GOLD); c.setLineWidth(1.6)
    c.circle(SEAL_CX, SEAL_CY, SR,    fill=0, stroke=1)
    c.setLineWidth(0.5);   c.circle(SEAL_CX, SEAL_CY, SR-5,  fill=0, stroke=1)
    c.setLineWidth(0.25);  c.circle(SEAL_CX, SEAL_CY, SR-8,  fill=0, stroke=1)
    c.setFillColor(GOLD); c.setFont(FS, 15)
    c.drawCentredString(SEAL_CX, SEAL_CY + 1, "VH")

    seal_star = c.beginPath()
    for k in range(16):
        a  = math.radians(k * 22.5 - 90)
        r  = 4.0 if k % 2 == 0 else 1.7
        px = SEAL_CX + r * math.cos(a)
        py = SEAL_CY - 11 + r * math.sin(a)
        if k == 0: seal_star.moveTo(px, py)
        else:      seal_star.lineTo(px, py)
    seal_star.close()
    c.setFillColor(GOLD); c.setFillAlpha(0.6)
    c.drawPath(seal_star, fill=1, stroke=0)
    c.setFillAlpha(1)

    arc_r = SR - 8
    def _arc_text(text, font, size, start_a, span, flip=False):
        n = len(text); c.setFont(font, size)
        for k, ch in enumerate(text):
            t = k / (n-1) if n > 1 else 0
            a = start_a + (-t if not flip else t) * span
            tx = SEAL_CX + arc_r * math.cos(a)
            ty = SEAL_CY + arc_r * math.sin(a)
            c.saveState(); c.translate(tx, ty)
            c.rotate(math.degrees(a) + (-90 if not flip else 90))
            c.drawCentredString(0, 0, ch); c.restoreState()

    c.setFillColor(colors.HexColor('#F5DFA0'))
    _arc_text("· VOLUNTEERHUB ·",       FB, 5.2,
              math.pi/2 + math.radians(74),  math.radians(148))
    _arc_text("· DIGITALLY VERIFIED ·", FB, 4.8,
              -math.pi/2 - math.radians(74), math.radians(148), flip=True)

    # ── Body text ────────────────────────────────────────────────
    ELEM_H = [12, 38, 12, 12, 38, 12, 16]
    avail  = BODY_TOP - BODY_BOT
    gap    = max((avail - sum(ELEM_H)) / (len(ELEM_H) - 1), 4)
    _y     = [BODY_TOP]

    def _next(h):
        _y[0] -= h
        val = _y[0]
        _y[0] -= gap
        return val

    # 1. Eyebrow
    y1 = _next(ELEM_H[0])
    for dx in [-120, 120]:
        c.setFillColor(GOLD); c.circle(CX+dx, y1+5, 1.5, fill=1, stroke=0)
    for dx in [-108, 108]:
        c.setFillColor(GOLD); c.setFillAlpha(0.5)
        c.circle(CX+dx, y1+5, 1.0, fill=1, stroke=0)
    c.setFillAlpha(1); c.setFillColor(GOLD_D); c.setFont(FL, 7.5)
    c.drawCentredString(CX, y1, "CERTIFICATE  OF  PARTICIPATION")

    # 2. Title
    y2 = _next(ELEM_H[1])
    c.setFillColor(NAVY); c.setFillAlpha(0.06); c.setFont(FS, 36)
    c.drawCentredString(CX+1, y2-1, "Certificate of Participation")
    c.setFillAlpha(1); c.setFillColor(INK)
    c.drawCentredString(CX, y2, "Certificate of Participation")

    # 3. Ornate divider
    y3 = _next(ELEM_H[2]); dy = y3 + 6
    c.setStrokeColor(DIV); c.setLineWidth(0.5)
    c.line(CX-185, dy+2, CX-28, dy+2); c.line(CX+28, dy+2, CX+185, dy+2)
    c.setStrokeColor(GOLD_M); c.setLineWidth(1.0)
    c.line(CX-185, dy, CX-28, dy); c.line(CX+28, dy, CX+185, dy)
    c.saveState(); c.translate(CX, dy); c.rotate(45)
    c.setFillColor(GOLD); c.rect(-4, -4, 8, 8, fill=1, stroke=0); c.restoreState()
    c.setFillColor(GOLD_M)
    c.circle(CX-18, dy, 2.5, fill=1, stroke=0)
    c.circle(CX+18, dy, 2.5, fill=1, stroke=0)
    c.setFillColor(DIV)
    c.circle(CX-26, dy, 1.5, fill=1, stroke=0)
    c.circle(CX+26, dy, 1.5, fill=1, stroke=0)

    # 4. "This is to certify that"
    y4 = _next(ELEM_H[3])
    c.setFillColor(INK2); c.setFont(FL, 10)
    c.drawCentredString(CX, y4, "This is to certify that")

    # 5. Volunteer name + double underline
    y5 = _next(ELEM_H[4])
    c.setFillColor(INK); c.setFont(FSI, 34)
    c.drawCentredString(CX, y5, full_name)
    nw = c.stringWidth(full_name, FSI, 34)
    c.setStrokeColor(GOLD); c.setLineWidth(1.0)
    c.line(CX - nw/2 - 6, y5-5, CX + nw/2 + 6, y5-5)
    c.setStrokeColor(DIV); c.setLineWidth(0.4)
    c.line(CX - nw/2 - 2, y5-8, CX + nw/2 + 2, y5-8)

    # 6. Descriptor
    y6 = _next(ELEM_H[5])
    c.setFillColor(INK2); c.setFont(FL, 9.5)
    c.drawCentredString(CX, y6, "has successfully volunteered in the activity")

    # 7. Activity name
    _y[0] -= ELEM_H[6]
    aw = c.stringWidth(f"« {act_name} »", FB, 12) + 20
    c.setFillColor(NAVY); c.setFillAlpha(0.07)
    c.roundRect(CX - aw/2, _y[0] - 3, aw, 18, 9, fill=1, stroke=0)
    c.setFillAlpha(1); c.setFillColor(NAVY); c.setFont(FB, 12)
    c.drawCentredString(CX, _y[0], f"« {act_name} »")

    # ── Side vine ornaments ──────────────────────────────────────
    def vine(x, y_top, y_bot, flip=1):
        step = (y_top - y_bot) / 6
        for i in range(7):
            vy = y_top - i * step
            dx = flip * 10 * math.sin(i * math.pi / 3)
            c.setStrokeColor(GOLD); c.setStrokeAlpha(0.25); c.setLineWidth(0.5)
            c.circle(x + dx, vy, 2.5, fill=0, stroke=1)
            c.setFillColor(GOLD); c.setFillAlpha(0.12)
            c.circle(x + dx, vy, 2.5, fill=1, stroke=0)
            c.setFillAlpha(1); c.setStrokeAlpha(1)

    vine(MI+16,   BODY_TOP, BOX_TOP, flip=1)
    vine(W-MI-16, BODY_TOP, BOX_TOP, flip=-1)

    # ── Save & stream ─────────────────────────────────────────────
    c.save()
    buf.seek(0)
    safe_a = ''.join(ch for ch in act_name  if ch.isalnum() or ch in ' -_')[:30].strip().replace(' ', '_')
    safe_n = ''.join(ch for ch in full_name if ch.isalnum() or ch in ' -_').replace(' ', '_')
    dl = f"Certificate_{safe_n}_{safe_a}.pdf"
    return send_file(buf, as_attachment=True, download_name=dl, mimetype='application/pdf')


# ================================================================
# UPDATE BASIC DETAILS  (name, email, phone, gender)
# ================================================================
@volunteer_bp.route('/profile/details', methods=['POST'])
@volunteer_required
def update_details():
    vid        = session['volunteer_id']
    first_name = request.form.get('first_name', '').strip()
    last_name  = request.form.get('last_name',  '').strip()
    email      = request.form.get('email',      '').strip()
    phone      = request.form.get('phone',      '').strip()
    gender     = request.form.get('gender',     '').strip()

    if not first_name or not email:
        flash('First name and email are required.', 'error')
        return redirect(url_for('volunteer.dashboard'))

    cur = mysql.connection.cursor()

    # Check email not taken by another volunteer
    cur.execute(
        "SELECT volunteer_id FROM volunteer WHERE email=%s AND volunteer_id != %s",
        (email, vid)
    )
    if cur.fetchone():
        flash('That email is already in use by another account.', 'error')
        cur.close()
        return redirect(url_for('volunteer.dashboard'))

    cur.execute("""
        UPDATE volunteer
        SET first_name=%s, last_name=%s, email=%s, phone=%s, gender=%s
        WHERE volunteer_id=%s
    """, (first_name, last_name, email, phone, gender, vid))
    mysql.connection.commit()
    cur.close()

    flash('Profile details updated successfully!', 'success')
    return redirect(url_for('volunteer.dashboard'))