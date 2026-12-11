# Smart Home Energy Usage Prediction

A Flask-based app for predicting and visualizing smart home energy usage.

## Quick Start

### Prerequisites
- Python 3.11+ (recommended)
- Git (for version control)

### Setup
```powershell
# From the project root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```
The app starts on `http://127.0.0.1:5000/`.

## Project Structure
- `app.py`: Flask entry point
- `ml_models/`: ML model code and configs
- `utils/`: preprocessing and data utilities
- `templates/` & `static/`: UI templates and static assets

## Development
- Format & lint: add tools as needed
- Tests: add unit tests under a `tests/` folder (optional)

## Deployment
- Consider `gunicorn` or `waitress` for production
- Set environment variables via `.env` (kept out of VCS)

## Notes
- `.gitignore` excludes caches, env files, and training artifacts (`catboost_info/`).