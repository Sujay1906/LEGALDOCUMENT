# LexFlow — Legal Document Review Workflow

A modern, responsive full-stack web application built for **CSE326** to help legal teams manage documents, assign reviewers, track review stages, add clause comments, monitor due dates, and maintain a complete audit trail.

**Live Demo:** https://legal-document-review.vercel.app

## Tech Stack
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (`fetch` API)
- **Backend:** Python Flask
- **Database:** SQLite (`database.db`) locally, PostgreSQL (Neon) on Vercel

## Features
- **Authentication:** Role-based login/registration (`/login`) with one-click demo access (`Legal Admin` & `Reviewer`).
- **Executive Dashboard:** KPI cards, urgent/overdue documents table, recent activity timeline, pipeline analytics bar, and category distribution.
- **Document Repository:** Full CRUD, search by title/description, filter by status/category/priority, due dates with overdue alerts, and CSV export.
- **Review Workflow Pipeline:** 4-stage board (`Pending`, `In Review`, `Changes Required`, `Approved`) with inline status updates.
- **Reviewers Directory:** Manage legal reviewers and view assigned/active/approved workload counts.
- **Comments & Tags:** Add/remove document tags and post legal review comments per document.
- **Activity History:** Complete chronological audit log with search, action filters, and CSV export.

## Local Setup
```bash
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000` in your browser.
