# Quick Start: Email Notifications

## Step 1: Configure Email Settings

Open PowerShell in your project directory and run:

```powershell
# For Gmail (most common)
$env:SMTP_SERVER="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USERNAME="your-email@gmail.com"
$env:SMTP_PASSWORD="your-gmail-app-password"
$env:EMAIL_FROM="your-email@gmail.com"
$env:EMAIL_TO="recipient@email.com"
```

**Important for Gmail:**
- You need to create an **App Password** (not your regular password)
- Go to: Google Account → Security → 2-Step Verification → App Passwords
- Generate password for "Mail" and use that 16-character password

## Step 2: Start Your App

```powershell
python app.py
```

## Step 3: Test Email

1. Open your browser: `http://127.0.0.1:5000`
2. Go to **"Alerts"** page (in navigation)
3. In the **"Send Test Email"** card:
   - Enter your email address (or leave empty to use default)
   - Enter a test message
   - Click **"Send Test Email"**
4. Check your inbox!

## Step 4: Create an Alert

1. Click **"Add Alert"** button
2. Fill in:
   - Alert Name: e.g., "High Energy Usage"
   - Alert Type: Threshold Alert
   - Attribute: Energy
   - Threshold Value: e.g., 5.0
   - **Email Notification** is already checked ✓
   - Email Address: (optional, uses default if empty)
3. Click **"Save Alert"**

## Step 5: Test Alert

1. Upload your CSV data (if not already done)
2. Click **"Check Alerts"** button
3. If alert triggers, you'll receive an email automatically!

## Troubleshooting

**Email not sending?**
- Check all environment variables are set
- For Gmail: Make sure you're using App Password
- Check console/logs for error messages
- Verify email address format is correct

**Need help?**
- See `EMAIL_SETUP.md` for detailed instructions
- Check error messages in the browser (they're now more specific)

