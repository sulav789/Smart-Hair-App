-- Smart Student Hair-Length Monitoring System
-- SQLite Database Schema

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS admin (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_code TEXT NOT NULL UNIQUE,
    entry_date TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    result TEXT NOT NULL CHECK (result IN ('WITHIN_LIMIT', 'ABOVE_LIMIT', 'UNCERTAIN')),
    image_path TEXT,
    camera_id TEXT NOT NULL,
    hair_ratio REAL,
    confidence REAL NOT NULL DEFAULT 0.0,
    detection_status TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_entries_date ON entries(entry_date);
CREATE INDEX IF NOT EXISTS idx_entries_result ON entries(result);
CREATE INDEX IF NOT EXISTS idx_entries_timestamp ON entries(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_entries_code ON entries(entry_code);

CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    hair_threshold REAL NOT NULL DEFAULT 1.45,
    cooldown_seconds INTEGER NOT NULL DEFAULT 12,
    camera_index INTEGER NOT NULL DEFAULT 0,
    min_face_size INTEGER NOT NULL DEFAULT 80,
    detection_sensitivity REAL NOT NULL DEFAULT 1.15,
    uncertain_retry_count INTEGER NOT NULL DEFAULT 2,
    debug_mode INTEGER NOT NULL DEFAULT 0,
    lighting_compensation INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    ip_address TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    success INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time
    ON login_attempts(ip_address, attempted_at);
