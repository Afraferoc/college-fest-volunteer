from flask import Flask, render_template, request, redirect, session, flash
from config import Config
from db import mysql
from werkzeug.security import generate_password_hash, check_password_hash
import requests
import os

from admin.routes import admin_bp
from volunteer.routes import volunteer_bp
from organization.routes import org_bp

app = Flask(__name__)
app.config.from_object(Config)

# ==========================
# FILE UPLOAD CONFIG
# ==========================
UPLOAD_FOLDER = os.path.join('static', 'uploads', 'avatars')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024  # 2 MB max upload
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

mysql.init_app(app)

# ==========================
# BLUEPRINTS
# ==========================
from auth.routes import auth_bp
app.register_blueprint(auth_bp)
app.register_blueprint(admin_bp,      url_prefix="/admin")
app.register_blueprint(volunteer_bp,  url_prefix="/volunteer")
app.register_blueprint(org_bp,        url_prefix="/organization")

# ==========================
# INDEX
# ==========================
@app.route("/")
def index():
    return render_template("index.html")

# ==========================
# LOGOUT
# ==========================
@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully", "success")
    return redirect("/")

# ==========================
# RUN
# ==========================
if __name__ == "__main__":
    app.run(debug=True)