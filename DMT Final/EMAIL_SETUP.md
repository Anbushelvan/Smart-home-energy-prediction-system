# Email Notifications Setup Guide

The alerts system now uses automated email notifications instead of SMS. When an alert is triggered, you'll receive email notifications automatically.

## Setup Instructions

### 1. Set Environment Variables

Set these environment variables before running the app:

**Windows (PowerShell):**
```powershell
$env:SMTP_SERVER="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USERNAME="your-email@gmail.com"
$env:SMTP_PASSWORD="your-app-password"
$env:EMAIL_FROM="your-email@gmail.com"
$env:EMAIL_TO="recipient@email.com"  # Default recipient (optional)
```

**Linux/Mac:**
```bash
export SMTP_SERVER="smtp.gmail.com"
export SMTP_PORT="587"
export SMTP_USERNAME="your-email@gmail.com"
export SMTP_PASSWORD="your-app-password"
export EMAIL_FROM="your-email@gmail.com"
export EMAIL_TO="recipient@email.com"
```

**Or create a `.env` file** (recommended):
```
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-app-password
EMAIL_FROM=your-email@gmail.com
EMAIL_TO=recipient@email.com
```

### 2. Gmail Setup (Example)

1. **Enable 2-Factor Authentication** on your Gmail account
2. **Generate App Password:**
   - Go to Google Account Settings
   - Security → 2-Step Verification → App Passwords
   - Generate a new app password for "Mail"
   - Use this password (not your regular Gmail password)

3. **Configure Environment Variables:**
   - `SMTP_SERVER`: `smtp.gmail.com`
   - `SMTP_PORT`: `587`
   - `SMTP_USERNAME`: Your Gmail address
   - `SMTP_PASSWORD`: Your app password (16 characters)
   - `EMAIL_FROM`: Your Gmail address
   - `EMAIL_TO`: Default recipient (optional, can be set per alert)

### 3. Other Email Providers

**Outlook/Hotmail:**
```
SMTP_SERVER=smtp-mail.outlook.com
SMTP_PORT=587
```

**Yahoo:**
```
SMTP_SERVER=smtp.mail.yahoo.com
SMTP_PORT=587
```

**Custom SMTP:**
```
SMTP_SERVER=your-smtp-server.com
SMTP_PORT=587  # or 465 for SSL
```

### 4. Configure Alerts with Email

1. Go to the **Alerts** page
2. Click **"Add Alert"** or edit an existing alert
3. **"Send Email Notification"** is checked by default
4. Optionally enter a specific email address (or leave empty to use default)
5. Save the alert

### 5. Test Email Notifications

1. Use the **"Send Test Email"** card on the Alerts page
2. Enter email address (or leave empty for default)
3. Enter subject and message
4. Click **"Send Test Email"**

## Features

- **Automatic Email Sending**: Emails are sent automatically when alerts trigger
- **Default Email**: Set `EMAIL_TO` for a default recipient
- **Per-Alert Email**: Each alert can have its own email address
- **Test Email**: Send test emails to verify configuration
- **Error Handling**: Clear error messages if email fails

## Troubleshooting

### Email Not Sending?

1. **Check SMTP credentials**: Verify username and password are correct
2. **Check SMTP server/port**: Ensure correct settings for your provider
3. **Check firewall**: Port 587 should be open
4. **Check logs**: Look for error messages in console/logs
5. **Gmail users**: Make sure you're using an App Password, not your regular password

### Authentication Failed?

- Gmail: Use App Password, not regular password
- Enable "Less secure app access" (if available) or use App Passwords
- Check 2FA is enabled (required for App Passwords)

### Connection Refused?

- Check SMTP server address is correct
- Check SMTP port (587 for TLS, 465 for SSL)
- Check firewall/network settings

## Notes

- Email notifications are sent automatically when alerts trigger
- You'll receive both in-app notifications AND emails (if enabled)
- Email sending failures are logged but don't prevent in-app notifications
- Default email (`EMAIL_TO`) is used if alert doesn't specify one

