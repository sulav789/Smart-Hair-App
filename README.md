# Smart Student Hair-Length Monitoring System

A local-first Flask and OpenCV web application for school or college entrance screening. Using a Windows 11 laptop's built-in or USB webcam, the system detects people passing in front of the camera, estimates visible hair boundaries with **traditional computer vision** (no external AI APIs, cloud services, or generative AI), classifies the relative hair ratio against an administrator-configured threshold, and stores anonymous entry records with photographs in SQLite.

> **Privacy & Authorization Notice:** This application does **not** perform facial recognition or store student names/IDs. All records are anonymous (`ENT-YYYYMMDD-HHMMSS-XXXX`). Deploy only with institutional authorization and visible entrance signage informing students and visitors that camera monitoring is active.

---

## Features

- **Traditional Computer Vision Pipeline**: Haar Cascade face detection, CLAHE lighting normalization, adaptive YCrCb skin exclusion, LAB background separation, crown/temple hair seed modeling, connected-component filtering, Canny edge boundary verification, and explicit `UNCERTAIN` fallback.
- **Manual Check Camera Workflow**: Non-blocking daemon capture thread (`DirectShow` with automatic fallback on Windows 11) streams the live MJPEG preview and indicates when a person is aligned in view without auto-saving frames. Clicking **Check** captures and analyzes the person (with automatic retries on uncertain frames), saves one entry record, and updates the dashboard immediately. Includes camera device selector/scanner and debug overlay mode.
- **Administrator Dashboard & Live Monitoring**: Clean light-themed interface showing daily KPI totals, live webcam stream, latest capture details, and auto-refreshing recent entries.
- **Entry History & Detail Inspection**: Search by entry ID, filter by date range and result (`Within Limit`, `Above Limit`, `Uncertain`), paginate newest-to-oldest, inspect full captures, and delete records (alongside their `.jpg` files) with confirmation.
- **Real-Data Reports**: Daily summary breakdown and date-range filtering with **Excel (`.xlsx`)** export (`openpyxl`) and **PDF** export (`ReportLab`).
- **Security & Privacy**: PBKDF2-SHA256 password hashing, secure first-run administrator setup (no hardcoded credentials), Flask HTTP-only session authentication, CSRF token protection on forms and JSON APIs, login rate limiting, parameterized SQLite queries, and authenticated image serving (raw `storage/captures/` is never exposed statically).

---

## Project Structure

```text
smart hair app/
├── app.py                     # Flask application factory & local server entry point
├── config.py                  # Paths, session security, and default CV settings
├── requirements.txt           # Pinned Python dependencies (OpenCV 4.x w/ Haar Cascades)
├── run.bat                    # Windows 11 one-click launcher
├── README.md                  # Documentation, setup, calibration, and test guide
├── database/
│   ├── db.py                  # SQLite connection manager, schema init, settings & admin CRUD
│   └── schema.sql             # SQLite tables (admin, entries, settings, login_attempts)
├── camera/
│   ├── camera_manager.py      # Background webcam thread, Windows DirectShow/fallback, MJPEG
│   └── frame_processor.py     # Cooldown state machine, uncertain retries, one-record-per-event
├── detection/
│   ├── face_detector.py       # Haar Cascade face & eye detection + brightness/sharpness checks
│   ├── hair_detector.py       # Skin/background/torso exclusion & contiguous hair segmentation
│   └── measurement.py         # Relative hair_ratio computation, classification, debug overlay
├── routes/
│   ├── __init__.py            # CSRF validation and @login_required decorator
│   ├── auth.py                # First-run /setup, /login (with throttling), /logout
│   ├── dashboard.py           # /, /monitoring, /video_feed, camera & live status APIs
│   ├── entries.py             # /history, /entries/<id>, /captures/<id>, /entries/<id>/delete
│   ├── reports.py             # /reports, /reports/export/excel, /reports/export/pdf
│   └── settings.py            # /settings configuration and validation
├── services/
│   ├── entry_service.py       # Entry persistence, YYYY/MM photo storage, queries, deletion
│   └── report_service.py      # Real-data Excel (.xlsx) and PDF report builders
├── templates/                 # Responsive HTML5 templates (login, setup, dashboard, etc.)
├── static/                    # Custom light-theme CSS, vanilla JS modules, SVG assets
├── storage/                   # Runtime SQLite DB and storage/captures/YYYY/MM/*.jpg
└── tests/                     # Automated pytest suite (DB, CV pipeline, Flask integration)
```

---

## Windows 11 Installation & Startup

### 1. Prerequisites
- **Windows 11** with a built-in or USB webcam.
- **Python 3.10 – 3.14** installed (from python.org).
- Ensure Windows Camera privacy access is enabled:
  `Settings -> Privacy & security -> Camera -> Let desktop apps access your camera (On)`.

### 2. Create Virtual Environment & Install Dependencies
Open PowerShell or Command Prompt in the project folder:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

> **Note:** `requirements.txt` pins `opencv-python>=4.10.0,<5.0.0` because OpenCV 4.x bundles the required `haarcascade_frontalface_default.xml` and `haarcascade_eye.xml` files.

### 3. Start the Application
Double-click **`run.bat`** or run:

```powershell
.venv\Scripts\python.exe app.py
```

Open your browser to:
`http://127.0.0.1:5000`

### 4. First-Run Setup & Login
1. On first launch, SQLite tables (`storage/hair_monitor.db`) and default settings are created automatically.
2. Navigating to `http://127.0.0.1:5000` redirects to `/setup`, where you create the initial administrator username and password (minimum 8 characters).
3. Sign in at `/login` to access the dashboard, live monitoring, history, reports, and settings.

---

## Computer Vision Algorithm, Calibration & Limitations

### How the Pipeline Works
1. **Image Quality & Lighting Gate (`detection/face_detector.py`)**:
   - Checks frame mean brightness (rejects underexposed `< 40` or overexposed `> 230` frames) and Laplacian variance sharpness.
   - Optionally applies CLAHE lighting normalization before running `haarcascade_frontalface_default.xml` (and `haarcascade_eye.xml` for confidence verification).
   - Ensures adequate headroom above the face and horizontal margin so the crown and lower hair are visible.
2. **Hair Boundary Segmentation (`detection/hair_detector.py`)**:
   - **Skin Exclusion**: Samples the central cheek/forehead patch inside the face box in `YCrCb` space to build an adaptive skin mask.
   - **Background Modeling**: Samples outer upper-left/right strips in `LAB` color space to separate foreground from wall/doorway background.
   - **Hair Appearance Seed**: Samples non-skin foreground pixels in the crown and temple anchor zone above/beside the forehead, adapting automatically to dark, brown, blonde, or gray hair.
   - **Torso & Noise Rejection**: Enforces stricter color matching across the central chest below the chin and keeps only connected components anchored to the head/temples.
   - **Edge Support & Confidence**: Checks Canny gradient support along the segmented boundary and rejects background bleed or weak contrast as `UNCERTAIN`.
3. **Normalized Measurement (`detection/measurement.py`)**:
   - Computes:
     `hair_ratio = visible_hair_vertical_span / detected_face_height`
   - Compares `hair_ratio` against the configured `hair_threshold` (default `1.45`):
     - Low confidence / failed checks -> **`UNCERTAIN`** (never forced into a pass/fail guess)
     - `hair_ratio <= hair_threshold` -> **`WITHIN_LIMIT`**
     - `hair_ratio > hair_threshold` -> **`ABOVE_LIMIT`**

### Calibration Procedure
1. Position the webcam at approximate eye/chest height facing a **plain, matte, evenly lit background** (avoid bright windows behind students or dark unlit doorways).
2. Open **Monitoring** (`http://127.0.0.1:5000/monitoring`), enable **Show Debug Boundaries**, and start the camera.
3. Have a few test volunteers with clearly short hair and longer hair stand at the expected entrance distance and note their displayed `Ratio` in the debug banner.
4. Adjust **Hair Ratio Threshold** on the **Settings** page (`/settings`):
   - Lower values (`1.25–1.35`) are stricter (ear/jaw length).
   - Higher values (`1.60–1.90`) are more permissive (collar/shoulder length).

### Honest Technical Limitations
- **Not a physical measurement**: A single monocular 2D webcam image cannot measure physical hair length in inches or centimeters; `hair_ratio` is strictly a relative 2D image ratio normalized by face box height.
- **Background similarity**: If a person's hair color closely matches the wall or shadow behind them, boundary contrast drops and the system will intentionally return `UNCERTAIN`.
- **Headwear & hairstyles**: Hats, caps, hoods, hijabs, or hair tied tightly behind the head alter or occlude visible hair boundaries.
- **Pose sensitivity**: Haar Cascades require roughly frontal faces; steep side profiles or downward gazes may not trigger face detection.

---

## Testing

### 1. Automated Software Tests (No Webcam Required)
Automated tests verify SQLite initialization/persistence, password hashing, CSRF & login lockout, synthetic-portrait hair segmentation, threshold comparison, uncertain retries, cooldown single-record enforcement, history search/filters, Excel/PDF exports, and entry deletion:

```powershell
.venv\Scripts\python.exe -m pytest -v
```

> **Note:** Automated tests use synthetic test portraits and mocked `FaceDetector` / frame inputs. They do **not** test physical webcam hardware.

### 2. Live Webcam Hardware Testing (Manual on Windows 11)
1. Start the app via `run.bat` and sign in.
2. Open **Monitoring**, click **Detect Cameras**, select `Camera 0` (or your USB webcam index), and click **Start Camera**.
3. Verify the live MJPEG preview displays smoothly and status shows `Connected (CAM-0)`.
4. Stand in front of the camera so the status shows a person is detected, then click **Check** to capture and analyze the frame.
5. Confirm a single entry is recorded and the new photograph appears in **Dashboard** and **Entry History** (without duplicate captures occurring passively).
6. Test disconnecting/blocking the webcam and verify a clear error message appears without crashing the server.

---

## Future Online Deployment Architecture
- **Database**: Replace `database/db.py` SQLite connections with PostgreSQL (`psycopg`) while keeping the service layer (`services/`) unchanged.
- **Storage**: Swap local `storage/captures/` file writes in `services/entry_service.py` for private S3/Azure Blob storage with signed/authenticated proxy downloads.
- **WSGI Server**: Run behind `waitress` (Windows) or `gunicorn` + Nginx TLS reverse proxy, and set environment variables `FLASK_SECRET_KEY` and `SESSION_COOKIE_SECURE=1`.
