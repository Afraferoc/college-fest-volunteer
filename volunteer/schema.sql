-- Volunteer Hub Consolidated Schema (MySQL)

CREATE DATABASE IF NOT EXISTS fest_management;
USE fest_management;

-- ==========================================
-- 1. TABLES
-- ==========================================

-- Admin Table
CREATE TABLE IF NOT EXISTS admin (
    admin_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password VARCHAR(255) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Volunteer Table
CREATE TABLE IF NOT EXISTS volunteer (
    volunteer_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name   VARCHAR(50) NOT NULL,
    last_name    VARCHAR(50) NOT NULL,
    email        VARCHAR(100) UNIQUE NOT NULL,
    password     VARCHAR(255) NOT NULL,
    gender       ENUM('Male', 'Female', 'Other'),
    phone        VARCHAR(15),
    skills       TEXT,
    profile_picture VARCHAR(255) DEFAULT NULL,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX (email)
);

-- Organization Table
CREATE TABLE IF NOT EXISTS organization (
    org_id         INT AUTO_INCREMENT PRIMARY KEY,
    name           VARCHAR(100) NOT NULL,
    email          VARCHAR(100) UNIQUE NOT NULL,
    password       VARCHAR(255) NOT NULL,
    phone          VARCHAR(15),
    address        TEXT,
    representative VARCHAR(100),
    profile_picture VARCHAR(255) DEFAULT NULL,
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX (email)
);

-- Activity Table
CREATE TABLE IF NOT EXISTS activity (
    activity_id INT AUTO_INCREMENT PRIMARY KEY,
    org_id      INT NOT NULL,
    name        VARCHAR(100) NOT NULL,
    type        VARCHAR(50),
    place       VARCHAR(100),
    description TEXT,
    start_date  DATE,
    end_date    DATE,
    reg_open    DATETIME,
    reg_close   DATETIME,
    work_completed BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (org_id) REFERENCES organization(org_id) ON DELETE CASCADE,
    INDEX (org_id)
);

-- Activity Positions Table
CREATE TABLE IF NOT EXISTS activity_position (
    position_id     INT AUTO_INCREMENT PRIMARY KEY,
    activity_id     INT NOT NULL,
    title           VARCHAR(100) NOT NULL,
    required_skills TEXT,
    slots           INT DEFAULT 1,
    filled          INT DEFAULT 0,
    FOREIGN KEY (activity_id) REFERENCES activity(activity_id) ON DELETE CASCADE
);

-- Volunteer Activity (Applications/Assignments)
CREATE TABLE IF NOT EXISTS volunteer_activity (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    volunteer_id  INT NOT NULL,
    activity_id   INT NOT NULL,
    position_id   INT,
    role          VARCHAR(50) DEFAULT '', 
    status        ENUM('Applied', 'Assigned', 'Awaiting Approval', 'Approved', 'Rejected') DEFAULT 'Applied',
    attendance    BOOLEAN DEFAULT FALSE,
    performance_rating INT DEFAULT NULL,
    cert_status   ENUM('Pending', 'Issued', 'Denied') DEFAULT 'Pending',
    applied_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (volunteer_id) REFERENCES volunteer(volunteer_id) ON DELETE CASCADE,
    FOREIGN KEY (activity_id)  REFERENCES activity(activity_id)  ON DELETE CASCADE,
    FOREIGN KEY (position_id)  REFERENCES activity_position(position_id) ON DELETE SET NULL,
    UNIQUE(volunteer_id, activity_id),
    INDEX (status)
);

-- Notifications Table
CREATE TABLE IF NOT EXISTS notification (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,
    volunteer_id    INT NOT NULL,
    activity_id     INT,
    position_id     INT,
    message         TEXT NOT NULL,
    is_read         BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (volunteer_id) REFERENCES volunteer(volunteer_id) ON DELETE CASCADE,
    FOREIGN KEY (activity_id)  REFERENCES activity(activity_id)  ON DELETE SET NULL,
    FOREIGN KEY (position_id)  REFERENCES activity_position(position_id) ON DELETE SET NULL,
    INDEX (volunteer_id, is_read)
);

-- Attendance Table (Multi-day tracking)
CREATE TABLE IF NOT EXISTS attendance (
    attendance_id   INT AUTO_INCREMENT PRIMARY KEY,
    volunteer_id    INT NOT NULL,
    activity_id     INT NOT NULL,
    date           DATE NOT NULL,
    status         ENUM('Present', 'Absent') DEFAULT 'Absent',
    marked_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (volunteer_id) REFERENCES volunteer(volunteer_id) ON DELETE CASCADE,
    FOREIGN KEY (activity_id)  REFERENCES activity(activity_id)  ON DELETE CASCADE,
    UNIQUE(volunteer_id, activity_id, date)
);

-- ==========================================
-- 2. INDEXES for Efficiency
-- ==========================================
-- (Indexes are now moved into table definitions for idempotency)

-- ==========================================
-- 3. VIEWS
-- ==========================================

-- View for Activity Details (with join counts)
CREATE OR REPLACE VIEW v_activity_details AS
SELECT 
    a.activity_id,
    a.org_id,
    a.name AS activity_name,
    a.type,
    a.place,
    a.start_date,
    a.end_date,
    a.reg_close,
    (SELECT COUNT(*) FROM activity_position ap WHERE ap.activity_id = a.activity_id) AS total_positions,
    (SELECT COUNT(*) FROM volunteer_activity va WHERE va.activity_id = a.activity_id AND va.status = 'Approved') AS approved_volunteers,
    (SELECT COUNT(*) FROM volunteer_activity va WHERE va.activity_id = a.activity_id) AS total_applicants
FROM activity a;

-- View for Volunteer Dashboard
CREATE OR REPLACE VIEW v_volunteer_applications AS
SELECT 
    va.id AS application_id,
    va.volunteer_id,
    va.activity_id,
    a.name AS activity_name,
    a.start_date,
    a.end_date,
    a.work_completed,
    ap.title AS position_title,
    va.status,
    va.role,
    va.cert_status,
    va.performance_rating
FROM volunteer_activity va
JOIN activity a ON va.activity_id = a.activity_id
LEFT JOIN activity_position ap ON va.position_id = ap.position_id;

-- ==========================================
-- 4. PROCEDURES
-- ==========================================

DELIMITER //

DROP PROCEDURE IF EXISTS sp_assign_volunteer //
CREATE PROCEDURE sp_assign_volunteer(
    IN p_va_id INT,
    IN p_position_id INT
)
BEGIN
    UPDATE volunteer_activity 
    SET position_id = p_position_id, 
        role = 'Assigned', 
        status = 'Assigned'
    WHERE id = p_va_id;
END //

DROP PROCEDURE IF EXISTS sp_approve_volunteer //
CREATE PROCEDURE sp_approve_volunteer(
    IN p_va_id INT
)
BEGIN
    DECLARE v_vol_id INT;
    DECLARE v_act_id INT;
    DECLARE v_pos_id INT;
    DECLARE v_msg TEXT;
    
    SELECT volunteer_id, activity_id, position_id 
    INTO v_vol_id, v_act_id, v_pos_id 
    FROM volunteer_activity WHERE id = p_va_id;
    
    UPDATE volunteer_activity 
    SET status = 'Approved', role = 'Approved' 
    WHERE id = p_va_id;
    
    SET v_msg = CONCAT('Congratulations! Your application for activity ID ', v_act_id, ' has been approved.');
    INSERT INTO notification (volunteer_id, activity_id, position_id, message)
    VALUES (v_vol_id, v_act_id, v_pos_id, v_msg);
END //

-- ==========================================
-- 5. TRIGGERS
-- ==========================================

DROP TRIGGER IF EXISTS trg_volunteer_phone_check //
CREATE TRIGGER trg_volunteer_phone_check
BEFORE INSERT ON volunteer
FOR EACH ROW
BEGIN
    IF NEW.phone IS NOT NULL AND LENGTH(NEW.phone) < 10 THEN
        SIGNAL SQLSTATE '45000' 
        SET MESSAGE_TEXT = 'Phone number must be at least 10 digits';
    END IF;
END //

DROP TRIGGER IF EXISTS trg_org_phone_check //
CREATE TRIGGER trg_org_phone_check
BEFORE INSERT ON organization
FOR EACH ROW
BEGIN
    IF NEW.phone IS NOT NULL AND LENGTH(NEW.phone) < 10 THEN
        SIGNAL SQLSTATE '45000' 
        SET MESSAGE_TEXT = 'Organization phone number must be at least 10 digits';
    END IF;
END //

DROP TRIGGER IF EXISTS trg_update_filled_count //
CREATE TRIGGER trg_update_filled_count
AFTER UPDATE ON volunteer_activity
FOR EACH ROW
BEGIN
    IF NEW.status = 'Approved' AND (OLD.status != 'Approved' OR OLD.status IS NULL) THEN
        IF NEW.position_id IS NOT NULL THEN
            UPDATE activity_position 
            SET filled = filled + 1 
            WHERE position_id = NEW.position_id;
        END IF;
    ELSEIF NEW.status != 'Approved' AND OLD.status = 'Approved' THEN
        IF NEW.position_id IS NOT NULL THEN
            UPDATE activity_position 
            SET filled = GREATEST(0, filled - 1) 
            WHERE position_id = NEW.position_id;
        END IF;
    END IF;
END //

DELIMITER ;

-- ==========================================
-- 6. DEFAULT DATA
-- ==========================================
username: admin
password: [admin123]
INSERT IGNORE INTO admin (username, password) VALUES ('admin', '240be518fabd2724ddb6f04eeb1da5967448d7e831c08c8fa822809f74c720a9'); 
-- Note: Replace with actual hash in production.

CREATE OR REPLACE VIEW v_volunteer_applications AS
SELECT 
    va.id AS application_id,
    va.volunteer_id,
    va.activity_id,
    a.name AS activity_name,
    a.start_date,
    a.end_date,
    ap.title AS position_title,
    va.status,
    va.role,
    va.cert_status,
    va.performance_rating,
    a.work_completed
FROM volunteer_activity va
JOIN activity a ON va.activity_id = a.activity_id
LEFT JOIN activity_position ap ON va.position_id = ap.position_id;

ALTER TABLE volunteer_activity 
MODIFY COLUMN cert_status ENUM('Pending','Approved','Rejected','Issued','Denied') DEFAULT 'Pending';