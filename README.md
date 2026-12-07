# SplitMate

A modern, production-ready expense-sharing web application built with **Django**, **Tailwind CSS**, **HTMX**, **Chart.js**, **WhiteNoise**, and **Neon PostgreSQL**.

## Features

- **Authentication & Profile**: Register, login (username or email), password reset, profile photo upload, currency display preference, and password change.
- **Friends & Direct Expenses**: Search users by username/email, send/accept/reject friend requests, view per-friend net balances and shared history.
- **Groups & Debt Simplification**: Dedicated group dashboards with member roles, invitations, CSV exports, and greedy min-cash-flow debt simplification.
- **Precision Splitting Engine**: Exact `Decimal` splitting by **Equally**, **Exact Amounts**, **Percentages**, or **Shares** with deterministic remainder distribution.
- **Settlements & History**: Record Cash, UPI, or Bank Transfer settlements with instant balance updates.
- **Budgets, Recurring & Reports**: Monthly budget utilization bars, automated recurring expenses (daily/weekly/monthly/yearly), activity feed, in-app notifications, and CSV exports.

## Local Setup

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Demo accounts (password: `DemoUser@123`):
- `chirag` (`chirag@splitmate.demo`)
- `rahul` (`rahul@splitmate.demo`)
- `aman` (`aman@splitmate.demo`)
- `priya` (`priya@splitmate.demo`)

## Neon PostgreSQL Setup

1. Create a free project on [Neon](https://neon.tech).
2. Copy the PostgreSQL connection string (`postgresql://...?sslmode=require`).
3. Set `DATABASE_URL` in your `.env` (for local testing) or Render Environment Variables (for production).
4. Run `python manage.py migrate`.

## Deploy to Render

1. Push this repository to GitHub.
2. In Render, choose **New + -> Blueprint** and connect your GitHub repository (uses `render.yaml` and `build.sh`).
3. Provide your Neon `DATABASE_URL` when prompted.
4. Deploy — Render automatically runs `collectstatic`, `migrate`, and starts Gunicorn.
