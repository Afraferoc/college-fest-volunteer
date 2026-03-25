"""Auth routes: login, register, logout"""
import requests
from flask import render_template, request, redirect, url_for, flash, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from auth import auth_bp
from db import mysql

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == "POST":
        # reCAPTCHA verification
        recaptcha_response = request.form.get("g-recaptcha-response")
        payload = {
            "secret": current_app.config.get("RECAPTCHA_SECRET"),
            "response": recaptcha_response
        }
        try:
            r = requests.post("https://www.google.com/recaptcha/api/siteverify", data=payload)
            result = r.json()
            if not result.get("success"):
                flash("reCAPTCHA verification failed", "error")
                return redirect(url_for('auth.login'))
        except Exception:
            # Fallback if reCAPTCHA service is down
            pass

        role = request.form.get("role")
        email = request.form.get("email")
        password = request.form.get("password")

        cur = mysql.connection.cursor()

        if role == "volunteer":
            cur.execute("SELECT volunteer_id, password FROM volunteer WHERE email=%s", (email,))
        else:
            cur.execute("SELECT org_id, password FROM organization WHERE email=%s", (email,))

        user = cur.fetchone()
        cur.close()

        if user and check_password_hash(user[1], password):
            session["user_id"] = user[0]
            session["role"] = role
            if role == "volunteer":
                session["volunteer_id"] = user[0]
            else:
                session["org_id"] = user[0]
            return redirect(f"/{role}/dashboard")

        flash("Invalid email or password", "error")
        return redirect(url_for('auth.login'))

    return render_template("login.html")

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == "POST":
        # reCAPTCHA verification
        recaptcha_response = request.form.get("g-recaptcha-response")
        payload = {
            "secret": current_app.config.get("RECAPTCHA_SECRET"),
            "response": recaptcha_response
        }
        try:
            r = requests.post("https://www.google.com/recaptcha/api/siteverify", data=payload)
            result = r.json()
            if not result.get("success"):
                flash("reCAPTCHA verification failed", "error")
                return redirect(url_for('auth.register'))
        except Exception:
            pass

        role = request.form.get("role")
        email = request.form.get("email")
        password_raw = request.form.get("password")
        password = generate_password_hash(password_raw)

        cur = mysql.connection.cursor()

        # Check existing account
        if role == "volunteer":
            cur.execute("SELECT volunteer_id FROM volunteer WHERE email=%s", (email,))
        else:
            cur.execute("SELECT org_id FROM organization WHERE email=%s", (email,))

        if cur.fetchone():
            cur.close()
            flash("Email already registered", "warning")
            return redirect(url_for('auth.register'))

        # Insert data
        if role == "volunteer":
            first_name = request.form.get("first_name")
            last_name = request.form.get("last_name")
            gender = request.form.get("gender")
            phone = request.form.get("phone")

            cur.execute("""
                INSERT INTO volunteer (first_name, last_name, email, password, gender, phone)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (first_name, last_name, email, password, gender, phone))
        else:
            name = request.form.get("name")
            rep = request.form.get("representative")
            phone = request.form.get("org_phone")
            address = request.form.get("address")

            cur.execute("""
                INSERT INTO organization (name, email, password, phone, address, representative)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (name, email, password, phone, address, rep))

        mysql.connection.commit()
        cur.close()

        flash("Registration successful. Please login.", "success")
        return redirect(url_for('auth.login'))

    return render_template("register.html")

@auth_bp.route('/logout')
def logout():
    session.clear()
    flash("Successfully logged out.", "success")
    return redirect("/")
