# How to Set Environment Variables on Windows

## Method 1: Temporary (Current PowerShell Session Only)

Open PowerShell in your project directory and run these commands:

```powershell
# Navigate to your project
cd C:\Users\lenan\OneDrive\Desktop\DMT

# Set email environment variables
$env:SMTP_SERVER="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USERNAME="your-email@gmail.com"
$env:SMTP_PASSWORD="your-app-password-here"
$env:EMAIL_FROM="your-email@gmail.com"
$env:EMAIL_TO="recipient@email.com"

# Verify they're set (optional)
echo $env:SMTP_USERNAME
echo $env:EMAIL_FROM

# Now start your app
python app.py
```

**Note:** These variables only last for the current PowerShell window. Close it and you'll need to set them again.

---

## Method 2: Permanent (System-Wide)

### Option A: Using System Properties (GUI)

1. **Open System Properties:**
   - Press `Win + R`
   - Type: `sysdm.cpl` and press Enter
   - OR: Right-click "This PC" → Properties → Advanced system settings

2. **Set Environment Variables:**
   - Click "Environment Variables" button
   - Under "User variables" (or "System variables"), click "New"
   - Add each variable:
     - Variable name: `SMTP_SERVER`
     - Variable value: `smtp.gmail.com`
     - Click "OK"
   - Repeat for all variables:
     - `SMTP_PORT` = `587`
     - `SMTP_USERNAME` = `your-email@gmail.com`
     - `SMTP_PASSWORD` = `your-app-password`
     - `EMAIL_FROM` = `your-email@gmail.com`
     - `EMAIL_TO` = `recipient@email.com`

3. **Restart PowerShell/Command Prompt** for changes to take effect

### Option B: Using PowerShell (Permanent)

Run PowerShell **as Administrator** and execute:

```powershell
# Set user-level environment variables (permanent)
[System.Environment]::SetEnvironmentVariable("SMTP_SERVER", "smtp.gmail.com", "User")
[System.Environment]::SetEnvironmentVariable("SMTP_PORT", "587", "User")
[System.Environment]::SetEnvironmentVariable("SMTP_USERNAME", "your-email@gmail.com", "User")
[System.Environment]::SetEnvironmentVariable("SMTP_PASSWORD", "your-app-password", "User")
[System.Environment]::SetEnvironmentVariable("EMAIL_FROM", "your-email@gmail.com", "User")
[System.Environment]::SetEnvironmentVariable("EMAIL_TO", "recipient@email.com", "User")
```

**Restart PowerShell** after running these commands.

---

## Method 3: Using .env File (Recommended for Development)

Create a file named `.env` in your project root (`C:\Users\lenan\OneDrive\Desktop\DMT\.env`):

```
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-app-password
EMAIL_FROM=your-email@gmail.com
EMAIL_TO=recipient@email.com
```

Then modify `app.py` to load from `.env` file (add at the top):

```python
from dotenv import load_dotenv
load_dotenv()
```

And install python-dotenv:
```powershell
pip install python-dotenv
```

---

## Method 4: Quick Setup Script

Create a file `set_email_env.ps1` in your project:

```powershell
# Email Configuration Script
$env:SMTP_SERVER="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USERNAME="your-email@gmail.com"
$env:SMTP_PASSWORD="your-app-password"
$env:EMAIL_FROM="your-email@gmail.com"
$env:EMAIL_TO="recipient@email.com"

Write-Host "Email environment variables set!" -ForegroundColor Green
Write-Host "Starting app..." -ForegroundColor Yellow
python app.py
```

Then run:
```powershell
.\set_email_env.ps1
```

---

## Verify Environment Variables

To check if variables are set:

```powershell
# Check individual variable
echo $env:SMTP_USERNAME

# Check all email-related variables
$env:SMTP_SERVER
$env:SMTP_PORT
$env:SMTP_USERNAME
$env:SMTP_PASSWORD
$env:EMAIL_FROM
$env:EMAIL_TO
```

---

## Quick Start (Easiest Method)

**For testing/development, use Method 1:**

1. Open PowerShell in your project folder
2. Copy and paste these (replace with your actual values):

```powershell
$env:SMTP_SERVER="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USERNAME="your-email@gmail.com"
$env:SMTP_PASSWORD="your-16-char-app-password"
$env:EMAIL_FROM="your-email@gmail.com"
$env:EMAIL_TO="your-email@gmail.com"
```

3. Run: `python app.py`

**For permanent setup, use Method 2 (Option A - GUI)** - it's the easiest for permanent setup.

---

## Gmail App Password Setup

1. Go to: https://myaccount.google.com/security
2. Enable **2-Step Verification** (if not already enabled)
3. Go to: **App Passwords**
4. Select app: **Mail**
5. Select device: **Other (Custom name)** → Type "Energy Monitor"
6. Click **Generate**
7. Copy the 16-character password (no spaces)
8. Use this password in `SMTP_PASSWORD`

---

## Troubleshooting

**Variables not working?**
- Make sure PowerShell is restarted after permanent setup
- Check spelling of variable names (case-sensitive in some cases)
- Verify values don't have extra spaces

**Still having issues?**
- Use Method 1 (temporary) to test first
- Check if variables are set: `echo $env:SMTP_USERNAME`
- Make sure you're in the same PowerShell window where you set them

