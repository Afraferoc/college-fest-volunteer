# 🚀 Volunteer Hub — Optimized Management System

A modern Flask-based volunteer management platform with an optimized **MySQL Relational Database** backend, featuring advanced triggers, stored procedures, and efficient views for performance.

## ✨ Key Features
- **Relational Database**: Normalized MySQL schema with optimized indexes.
- **Advanced DB Features**: 
    - **Triggers**: Automated input validation and automatic slot-count updates.
    - **Stored Procedures**: Encapsulated business logic for approvals and assignments.
    - **Views**: Performance-optimized data retrieval for dashboards.
- **Glassmorphism UI**: Modern, sleek front-end design with responsive sidebars.
- **Blueprint Architecture**: Scalable Flask structure for Admin, Volunteer, and Organization modules.

## 🛠️ Setup & Installation

```powershell
# 1. Clone & Enter Project
cd volunteer

# 2. Install Dependencies
pip install -r requirements.txt

# 3. Initialize Database (MySQL)
# In PowerShell:
Get-Content schema.sql | mysql -u root -p

# 4. Configure .env
# Edit .env with your MYSQL_PASSWORD and SECRET_KEY

# 5. Run the Application
python app.py
```

## 🔐 Default Admin Access
- **URL**: `http://127.0.0.1:5000/admin/login`
- **Username**: `admin`
- **Password**: `admin123`

## 📂 Project Structure
```
VOLUNTEER/
├── app.py              ← Main entry point & Flask initialization
├── config.py           ← Configuration & Environment loading
├── db.py               ← MySQL initialization (shared instance)
├── schema.sql          ← Consolidated MySQL schema/triggers/procs/views
├── .env                ← Database & app secret keys
│
├── admin/              ← Admin management blueprints
├── organization/       ← Organization activity & volunteer management
├── volunteer/          ← Volunteer dashboard & activity portal
├── static/             ← Glassmorphism CSS (styles.css) & JavaScript
└── templates/          ← Jinja2 templates (blueprinted)
```

## ⚖️ Roles & Access Control
| Role | Access |
|------|--------|
| **Volunteer** | Browse & apply to activities, manage skills, earn certificates |
| **Organization** | Create activities, manage/approve applicants, track attendance |
| **Admin** | System-wide oversight, user management, activity deletion |
