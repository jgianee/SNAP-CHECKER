# NEW-SNAP-CHECKER

New Snap Checker

Automated checking tool for multiple-choice answer sheets using image processing and OCR.

The app includes:
- a Flask backend for scanning and scoring
- a React + Vite frontend for upload, results, and answer sheet workflows

Repository: https://github.com/somamamama/NEW-SNAP-CHECKER

## Features

- Upload answer sheets in image or PDF format
- Detect marked bubbles using OpenCV-based OMR flow
- Extract text fields using OCR
- Review checking results in the web UI
- Export outputs for reporting and review

## Tech Stack

- Backend: Flask, OpenCV, NumPy, PyMuPDF, Pillow, pytesseract, Flask-CORS
- Frontend: React, Vite, React Router, CSS Modules

## Project Structure

```text
.
|- backend/
|  |- app.py
|  |- requirements.txt
|  |- Dockerfile
|  |- railway.json
|- frontend/
|  |- src/
|  |- package.json
|  |- vite.config.js
|- README.md
```

## Local Development

Prerequisites:
- Python 3.10+
- Node.js 18+

### 1) Run the backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Backend default URL: `http://localhost:5000`

### 2) Run the frontend

Open a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Frontend default URL: `http://localhost:5173`

## Deployment

- Frontend is configured for Vercel via `frontend/vercel.json`
- Backend is configured for Railway via `backend/railway.json` and `backend/Dockerfile`

## Notes

- OCR quality depends on scan/image quality and lighting.
- For best results, use clear and straight scans of filled answer sheets.
