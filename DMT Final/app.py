from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash, Response
import pandas as pd
import numpy as np
import uuid
import json
import os
from collections import deque
from datetime import datetime, timedelta

# Load environment variables from .env file if it exists
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv not installed, use system environment variables
from pywebpush import webpush, WebPushException
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.backends import default_backend
from datetime import datetime, timezone
import re
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError
from utils.data_store import DataStore
from utils.alerts_store import AlertsStore, Alert, AlertNotification
from utils.preprocess import validate_columns, required_columns, filter_dataframe, build_energy_dataset
from statsmodels.tsa.seasonal import seasonal_decompose
import logging
import threading
import time
import random


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
from ml_models.classic import (
    train_and_predict as classic_train_predict,
    train_and_predict_prepared as classic_train_predict_prepared,
    fit_predict_cached,
    metrics as classic_metrics,
)
from ml_models.config import MODELS, CANDIDATE_MODEL_IDS
from sklearn.linear_model import LinearRegression

# Simple in-process caches
# Engineered dataset cache speeds up repeated feature builds
ENGINEERED_CACHE = {}
# Fitted model cache reuses estimators foKOr identical dataset slices
MODEL_CACHE = {}


def _sanitize_for_json(obj):
    if isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    try:
        if isinstance(obj, (np.floating, np.integer)):
            v = float(obj)
            return v if np.isfinite(v) else None
    except Exception:
        pass
    if isinstance(obj, float):
        return obj if np.isfinite(obj) else None
    return obj

app = Flask(__name__)
app.secret_key = "change-this-secret-key"

# Initialize data store
data_store = DataStore()
alerts_store = AlertsStore()

# Set session lifetime to 1 day (in seconds)
app.permanent_session_lifetime = 86400

ALLOWED_EXTENSIONS = {"csv"}

# Email Configuration
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", "")
EMAIL_TO = os.environ.get("EMAIL_TO", "")  # Default recipient if not specified in alert

def send_email_notification(email_to: str, subject: str, message: str, is_test: bool = False) -> tuple[bool, str]:
    """Send email notification. Returns (success, error_message)."""
    # Check if email is configured
    if not SMTP_USERNAME or not SMTP_PASSWORD:
        return False, "Email not configured. Set SMTP_USERNAME and SMTP_PASSWORD environment variables."
    if not EMAIL_FROM:
        return False, "Email FROM address not configured. Set EMAIL_FROM environment variable."
    if not email_to:
        if EMAIL_TO:
            email_to = EMAIL_TO
        else:
            return False, "Email recipient not specified. Set EMAIL_TO environment variable or configure in alert."
    
    try:
        import smtplib
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
    except ImportError:
        return False, "Email libraries not available (smtplib should be built-in)"
    
    try:
        # Create message
        msg = MIMEMultipart()
        msg['From'] = EMAIL_FROM
        msg['To'] = email_to
        msg['Subject'] = subject if is_test else f"Energy Alert: {subject}"
        
        # Add body
        body = message if is_test else f"Energy Alert Notification\n\n{message}\n\nTimestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        msg.attach(MIMEText(body, 'plain'))
        
        # Send email
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(msg)
        server.quit()
        
        logger.info(f"Email sent to {email_to}")
        return True, "Email sent successfully"
    
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error sending email: {error_msg}")
        
        # Provide more specific error messages
        if "authentication" in error_msg.lower() or "login" in error_msg.lower():
            return False, f"Email authentication failed. Check your SMTP_USERNAME and SMTP_PASSWORD."
        elif "connection" in error_msg.lower() or "refused" in error_msg.lower():
            return False, f"Cannot connect to SMTP server. Check SMTP_SERVER and SMTP_PORT settings."
        else:
            return False, f"Email sending error: {error_msg}"

# Live data storage (global, in-memory). Not session-scoped so ESP can push regardless of UI session.
# Keys by device id, default device "default". Each holds recent samples as a deque.
LIVE_BUFFER = {}
LIVE_MAXLEN = 2000
SIMULATORS = {}  # device -> {"thread": Thread, "stop": Event, "interval": float}


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def get_session_id() -> str:
    """Get or create a session ID for the current user."""
    try:
        if "sid" not in session:
            session.permanent = True  # Make the session persistent
            session["sid"] = str(uuid.uuid4())
            logger.info(f"Created new session: {session['sid']}")
        return session["sid"]
    except Exception as e:
        logger.error(f"Error in get_session_id: {str(e)}")
        # Return a fallback session ID if there's an error
        return "default-session-id"


@app.route("/")
def home():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    stats = {
        "has_data": df is not None,
        "total_records": int(len(df)) if df is not None else 0,
        "total_appliances": int(df["Appliance"].nunique()) if df is not None and "Appliance" in df.columns else 0,
    }
    return render_template("index.html", stats=stats)


@app.route("/upload", methods=["GET", "POST"])
def upload():
    sid = get_session_id()
    if request.method == "POST":
        file = request.files.get("file")
        if file is None or file.filename == "":
            flash("No file selected", "warning")
            return redirect(request.url)
        if not allowed_file(file.filename):
            flash("Unsupported file type. Please upload a CSV.", "danger")
            return redirect(request.url)
        try:
            df = pd.read_csv(file)
            ok, msg = validate_columns(df)
            if not ok:
                flash(msg, "danger")
                return redirect(request.url)
            # Ensure Timestamp to datetime
            df["Timestamp"] = pd.to_datetime(df["Timestamp"], errors="coerce")
            df = df.dropna(subset=["Timestamp"]).sort_values("Timestamp")
            data_store.set_dataframe(sid, df)
            preview = df.head(100)
            return render_template("preview.html", columns=list(preview.columns), rows=preview.values.tolist(), n=len(df))
        except Exception as e:
            flash(f"Failed to read CSV: {e}", "danger")
            return redirect(request.url)
    return render_template("upload.html", required_columns=required_columns())


@app.route("/visualize")
def visualize():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        flash("Please upload a dataset first.", "info")
        return redirect(url_for("upload"))
    appliances = sorted(df["Appliance"].dropna().unique().tolist()) if "Appliance" in df.columns else []
    # Derive default start/end from dataset timestamps for datetime-local inputs
    try:
        ts = pd.to_datetime(df["Timestamp"], errors="coerce").dropna().sort_values()
        if len(ts) > 0:
            start_dt = ts.iloc[0]
            end_dt = ts.iloc[-1]
            viz_start = start_dt.strftime("%Y-%m-%dT%H:%M")
            viz_end = end_dt.strftime("%Y-%m-%dT%H:%M")
        else:
            viz_start = viz_end = ""
    except Exception:
        viz_start = viz_end = ""
    return render_template("visualize.html", appliances=appliances, viz_start=viz_start, viz_end=viz_end)


# Live page (ESP real-time view)
@app.route("/live")
def live_page():
    return render_template("live.html")

# Simulate Live page removed


def _get_device_buffer(device: str) -> deque:
    key = device or "esp32"
    if key not in LIVE_BUFFER:
        LIVE_BUFFER[key] = deque(maxlen=LIVE_MAXLEN)
    return LIVE_BUFFER[key]


# Ingest endpoint: accepts JSON or query params from ESP8266/ESP32
@app.route("/api/live/ingest", methods=["POST", "GET"])
def api_live_ingest():
    try:
        if request.method == "POST":
            payload = request.get_json(silent=True) or {}
        else:
            payload = request.args.to_dict()
        device = str(payload.get("device", "esp32"))
        ts = payload.get("timestamp")
        try:
            # normalize timestamp to ISO8601
            if ts:
                ts_iso = pd.to_datetime(ts, errors="coerce")
                if pd.isna(ts_iso):
                    raise ValueError("bad ts")
                ts_str = ts_iso.tz_localize(None).isoformat()
            else:
                ts_str = datetime.utcnow().isoformat()
        except Exception:
            ts_str = datetime.utcnow().isoformat()
        sample = {
            "Timestamp": ts_str,
            "Voltage": _safe_float(payload.get("voltage")),
            "Current": _safe_float(payload.get("current")),
            "Power": _safe_float(payload.get("power")),
            "Energy": _safe_float(payload.get("energy")),
            "Device": device,
        }
        buf = _get_device_buffer(device)
        buf.append(sample)
        return jsonify({"status": "ok", "device": device, "count": len(buf)})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


def _safe_float(v):
    try:
        if v is None or str(v).strip() == "":
            return None
        return float(v)
    except Exception:
        return None


# Latest data for plotting; optional device and max_samples
@app.route("/api/live/latest")
def api_live_latest():
    device = request.args.get("device", "esp32")
    try:
        max_samples = int(request.args.get("max_samples", 500))
    except Exception:
        max_samples = 500
    buf = list(_get_device_buffer(device))
    if len(buf) == 0:
        return jsonify({"series": [], "device": device, "count": 0})
    frame = pd.DataFrame(buf[-max(1, max_samples):])
    def series_payload(col):
        if col not in frame.columns:
            return None
        s = pd.to_numeric(frame[col], errors="coerce")
        if s.notna().sum() == 0:
            return None
        return {
            "x": frame["Timestamp"].astype(str).tolist(),
            "y": s.fillna(np.nan).astype(float).tolist(),
            "name": col
        }
    cols = [c for c in ["Voltage", "Current", "Power", "Energy"] if c in frame.columns]
    series = [sp for c in cols if (sp := series_payload(c)) is not None]
    return jsonify({"series": series, "device": device, "count": int(len(frame))})


# ----------------------------
# Random live data simulator
# ----------------------------
def _start_simulator(device: str, interval_sec: float = 60.0,
                     voltage_base: float = 220.0,
                     power_base_w: float = 800.0) -> bool:
    device = device or "esp32"
    if device in SIMULATORS and SIMULATORS[device]["thread"].is_alive():
        return False
    stop_evt = threading.Event()
    _get_device_buffer(device)  # ensure buffer exists

    def run():
        last_ts = datetime.utcnow()
        while not stop_evt.is_set():
            now = datetime.utcnow()
            dt = max((now - last_ts).total_seconds(), 0.0)
            if dt <= 0:
                dt = interval_sec
            last_ts = now

            v = max(180.0, random.gauss(voltage_base, 5.0))
            # vary power base a bit over time to emulate load changes
            p_w = max(10.0, random.gauss(power_base_w, power_base_w * 0.15))
            # current in A
            cur_a = p_w / max(v, 1e-6)
            # energy in kWh for this interval (per-interval, not cumulative)
            energy_kwh = (p_w / 1000.0) * (dt / 3600.0)

            sample = {
                "Timestamp": now.isoformat(),
                "Voltage": float(v),
                "Current": float(cur_a),
                "Power": float(p_w),
                "Energy": float(energy_kwh),
                "Device": device,
            }
            try:
                _get_device_buffer(device).append(sample)
            except Exception:
                pass

            # sleep remaining time in the interval
            # use short sleeps to be responsive to stop
            t_end = time.time() + interval_sec
            while time.time() < t_end and not stop_evt.is_set():
                time.sleep(0.1)

    th = threading.Thread(target=run, name=f"sim-{device}", daemon=True)
    SIMULATORS[device] = {"thread": th, "stop": stop_evt, "interval": float(interval_sec)}
    th.start()
    return True


def _stop_simulator(device: str) -> bool:
    device = device or "esp32"
    info = SIMULATORS.get(device)
    if not info:
        return False
    info["stop"].set()
    try:
        if info["thread"].is_alive():
            info["thread"].join(timeout=1.0)
    except Exception:
        pass
    SIMULATORS.pop(device, None)
    return True


@app.route("/api/live/sim/start", methods=["POST"]) 
def api_live_sim_start():
    try:
        data = request.get_json(silent=True) or {}
        device = str(data.get("device", request.args.get("device", "esp32")))
        interval = float(data.get("interval_sec", request.args.get("interval_sec", 60)))
        voltage = float(data.get("voltage_base", request.args.get("voltage_base", 220)))
        power_w = float(data.get("power_base_w", request.args.get("power_base_w", 800)))
        started = _start_simulator(device, max(0.2, interval), voltage, power_w)
        return jsonify({"status": "ok", "device": device, "started": started, "interval_sec": interval})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


@app.route("/api/live/sim/stop", methods=["POST"]) 
def api_live_sim_stop():
    try:
        data = request.get_json(silent=True) or {}
        device = str(data.get("device", request.args.get("device", "esp32")))
        stopped = _stop_simulator(device)
        return jsonify({"status": "ok", "device": device, "stopped": stopped})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 400


@app.route("/api/live/sim/status")
def api_live_sim_status():
    device = request.args.get("device", "esp32")
    info = SIMULATORS.get(device)
    running = bool(info and info["thread"].is_alive())
    interval = float(info["interval"]) if info else None
    return jsonify({"device": device, "running": running, "interval_sec": interval})


# Proxy pull: fetch ESP HTML (no firmware change), parse values, store, and return latest series
@app.route("/api/live/pull")
def api_live_pull():
    esp = request.args.get("esp")
    device = request.args.get("device", "esp32")
    if not esp:
        return jsonify({"error": "missing_esp"}), 400
    try:
        # Basic GET with short UA
        req = Request(esp, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        # Parse simple table values
        def find(pattern):
            m = re.search(pattern, html, re.IGNORECASE)
            return float(m.group(1)) if m else None
        v = find(r"Voltage\s*</th>\s*<td>\s*([0-9.]+)\s*V")
        c = find(r"Current\s*</th>\s*<td>\s*([0-9.]+)\s*mA")
        p = find(r"Power\s*</th>\s*<td>\s*([0-9.]+)\s*W")
        e = find(r"Energy\s*</th>\s*<td>\s*([0-9.]+)\s*kWh")
        sample = {
            "Timestamp": datetime.utcnow().isoformat(),
            "Voltage": v,
            "Current": c,
            "Power": p,
            "Energy": e,
            "Device": device,
        }
        _get_device_buffer(device).append(sample)
        # Return same payload as latest for convenience
        return api_live_latest()
    except (URLError, HTTPError, TimeoutError) as e:
        return jsonify({"error": "fetch_failed", "message": str(e) }), 502
    except Exception as e:
        return jsonify({"error": "parse_failed", "message": str(e)}), 500


@app.route("/api/data")
def api_data():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        return jsonify({"error": "no_data"}), 400

    appliance = request.args.get("appliance")
    start = request.args.get("start")
    end = request.args.get("end")

    fdf = filter_dataframe(df, appliance=appliance, start=start, end=end)
    # Optional: cap to most recent N samples
    ms_param = request.args.get("max_samples")
    try:
        max_samples = int(ms_param) if (ms_param is not None and str(ms_param).strip() != "") else None
    except Exception:
        max_samples = None
    if max_samples and len(fdf) > max_samples:
        fdf = fdf.tail(max_samples)

    def series_payload(col):
        return {
            "x": fdf["Timestamp"].astype(str).tolist(),
            "y": fdf[col].astype(float).tolist(),
            "name": col
        }

    cols = [c for c in ["Voltage", "Current", "Power", "Energy"] if c in fdf.columns]
    payload = {
        "series": [series_payload(c) for c in cols],
        "appliance": appliance,
        "count": int(len(fdf))
    }
    return jsonify(payload)

@app.route("/api/visualize/patterns", methods=["POST"])
def api_visualize_patterns():
    """Detect patterns: peak hours, daily/weekly patterns, unusual spikes/drops."""
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        return jsonify({"error": "no_data"}), 400
    
    req = request.get_json(force=True) or {}
    appliance = req.get("appliance")
    start = req.get("start")
    end = req.get("end")
    attribute = req.get("attribute", "Energy")
    
    fdf = filter_dataframe(df, appliance=appliance, start=start, end=end)
    if attribute not in fdf.columns:
        return jsonify({"error": f"Attribute '{attribute}' not found"}), 400
    
    fdf["Timestamp"] = pd.to_datetime(fdf["Timestamp"], errors="coerce")
    fdf = fdf.dropna(subset=["Timestamp"]).sort_values("Timestamp")
    fdf = fdf.set_index("Timestamp")
    
    series = pd.to_numeric(fdf[attribute], errors="coerce").dropna()
    if len(series) < 10:
        return jsonify({"error": "Not enough data"}), 400
    
    results = {}
    
    # 1. Peak hours detection
    try:
        if hasattr(series.index, 'hour'):
            hourly_avg = series.groupby(series.index.hour).mean()
            peak_hours = hourly_avg.nlargest(3).index.tolist()
            peak_hour_values = hourly_avg.nlargest(3).tolist()
            results["peak_hours"] = [
                {"hour": int(h), "value": float(v)} 
                for h, v in zip(peak_hours, peak_hour_values)
            ]
            results["hourly_pattern"] = {
                "hours": hourly_avg.index.tolist(),
                "values": hourly_avg.tolist()
            }
    except Exception as e:
        logger.error(f"Error detecting peak hours: {e}")
    
    # 2. Daily/Weekly patterns
    try:
        if hasattr(series.index, 'dayofweek'):
            daily_avg = series.groupby(series.index.dayofweek).mean()
            days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
            results["daily_pattern"] = {
                "days": [days[int(i)] for i in daily_avg.index],
                "values": daily_avg.tolist()
            }
            peak_day_idx = int(daily_avg.idxmax())
            results["peak_day"] = days[peak_day_idx]
    except Exception as e:
        logger.error(f"Error detecting daily patterns: {e}")
    
    # 3. Unusual spikes/drops detection (using z-score)
    try:
        mean_val = float(series.mean())
        std_val = float(series.std())
        if std_val > 0:
            z_scores = np.abs((series - mean_val) / std_val)
            threshold = 2.5  # 2.5 standard deviations
            anomalies = z_scores > threshold
            anomaly_indices = series.index[anomalies]
            anomaly_values = series[anomalies]
            
            spikes = []
            drops = []
            for idx, val in zip(anomaly_indices, anomaly_values):
                is_spike = val > mean_val
                spikes.append({"timestamp": idx.isoformat(), "value": float(val), "z_score": float(z_scores[idx])}) if is_spike else drops.append({"timestamp": idx.isoformat(), "value": float(val), "z_score": float(z_scores[idx])})
            
            results["spikes"] = sorted(spikes, key=lambda x: x["z_score"], reverse=True)[:20]  # Top 20
            results["drops"] = sorted(drops, key=lambda x: x["z_score"], reverse=True)[:20]  # Top 20
    except Exception as e:
        logger.error(f"Error detecting spikes/drops: {e}")
    
    # 4. Statistics summary
    results["stats"] = {
        "mean": float(series.mean()),
        "median": float(series.median()),
        "std": float(series.std()),
        "min": float(series.min()),
        "max": float(series.max()),
        "count": int(len(series))
    }
    
    return jsonify(_sanitize_for_json(results))


@app.route("/alerts")
def alerts_page():
    """Alerts management page."""
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        flash("Please upload a dataset first.", "info")
        return redirect(url_for("upload"))
    appliances = sorted(df["Appliance"].dropna().unique().tolist()) if "Appliance" in df.columns else []
    attributes = [c for c in ["Energy", "Power", "Current", "Voltage"] if c in df.columns]
    return render_template("alerts.html", appliances=appliances, attributes=attributes)

@app.route("/api/alerts", methods=["GET", "POST", "PUT", "DELETE"])
def api_alerts():
    """Manage alerts: GET (list), POST (create), PUT (update), DELETE (remove)."""
    sid = get_session_id()
    
    if request.method == "GET":
        alerts = alerts_store.get_alerts(sid)
        return jsonify([alert.to_dict() for alert in alerts])
    
    elif request.method == "POST":
        data = request.get_json(force=True) or {}
        alert_type = data.get("alert_type", "threshold")
        name = data.get("name", "Unnamed Alert")
        threshold = data.get("threshold")
        attribute = data.get("attribute", "Energy")
        appliance = data.get("appliance")
        enabled = data.get("enabled", True)
        spike_threshold = data.get("spike_threshold", 2.5)
        send_email = data.get("send_email", True)
        email_to = data.get("email_to")
        
        if alert_type == "threshold" and threshold is None:
            return jsonify({"error": "Threshold is required for threshold alerts"}), 400
        
        alert = Alert(
            alert_type=alert_type,
            name=name,
            threshold=threshold,
            attribute=attribute,
            appliance=appliance,
            enabled=enabled,
            spike_threshold=spike_threshold,
            send_email=send_email,
            email_to=email_to
        )
        alerts_store.add_alert(sid, alert)
        return jsonify(alert.to_dict())
    
    elif request.method == "PUT":
        data = request.get_json(force=True) or {}
        alert_id = data.get("id")
        if not alert_id:
            return jsonify({"error": "Alert ID required"}), 400
        
        updates = {}
        if "name" in data:
            updates["name"] = data["name"]
        if "threshold" in data:
            updates["threshold"] = data["threshold"]
        if "attribute" in data:
            updates["attribute"] = data["attribute"]
        if "appliance" in data:
            updates["appliance"] = data["appliance"]
        if "enabled" in data:
            updates["enabled"] = data["enabled"]
        if "spike_threshold" in data:
            updates["spike_threshold"] = data["spike_threshold"]
        if "send_email" in data:
            updates["send_email"] = data["send_email"]
        if "email_to" in data:
            updates["email_to"] = data["email_to"]
        
        alert = alerts_store.update_alert(sid, alert_id, updates)
        if alert:
            return jsonify(alert.to_dict())
        return jsonify({"error": "Alert not found"}), 404
    
    elif request.method == "DELETE":
        alert_id = request.args.get("id") or (request.get_json(force=True) or {}).get("id")
        if not alert_id:
            return jsonify({"error": "Alert ID required"}), 400
        
        if alerts_store.delete_alert(sid, alert_id):
            return jsonify({"status": "deleted"})
        return jsonify({"error": "Alert not found"}), 404

@app.route("/api/alerts/check", methods=["POST"])
def api_alerts_check():
    """Check current data against all enabled alerts."""
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        return jsonify({"error": "no_data"}), 400
    
    alerts = alerts_store.get_alerts(sid)
    enabled_alerts = [a for a in alerts if a.enabled]
    if not enabled_alerts:
        return jsonify({"triggered": [], "checked": 0})
    
    triggered = []
    df["Timestamp"] = pd.to_datetime(df["Timestamp"], errors="coerce")
    df = df.sort_values("Timestamp")
    
    for alert in enabled_alerts:
        try:
            # Filter by appliance if specified
            fdf = df.copy()
            if alert.appliance:
                fdf = fdf[fdf["Appliance"] == alert.appliance]
            
            if alert.attribute not in fdf.columns:
                continue
            
            series = pd.to_numeric(fdf[alert.attribute], errors="coerce").dropna()
            if len(series) == 0:
                continue
            
            # Check threshold alert
            if alert.alert_type == "threshold" and alert.threshold is not None:
                if alert.attribute == "Energy":
                    # For Energy, check if any value exceeds threshold
                    exceeded = series[series > alert.threshold]
                    if len(exceeded) > 0:
                        latest_exceeded = exceeded.iloc[-1]
                        latest_idx = series[series > alert.threshold].index[-1]
                        latest_timestamp = fdf.loc[latest_idx, "Timestamp"]
                        
                        message = f"{alert.name}: {alert.attribute} exceeded threshold {alert.threshold} (value: {latest_exceeded:.2f})"
                        if alert.appliance:
                            message += f" for {alert.appliance}"
                        
                        notification = AlertNotification(
                            alert_id=alert.id,
                            message=message,
                            value=float(latest_exceeded),
                            timestamp=latest_timestamp.isoformat()
                        )
                        alerts_store.add_notification(sid, notification)
                        
                        # Send email if enabled
                        if alert.send_email:
                            email_recipient = alert.email_to or EMAIL_TO
                            if email_recipient:
                                success, error_msg = send_email_notification(email_recipient, alert.name, message)
                                if not success:
                                    logger.warning(f"Failed to send email alert: {error_msg}")
                        
                        alert.last_triggered = latest_timestamp.isoformat()
                        alert.trigger_count += 1
                        triggered.append({
                            "alert_id": alert.id,
                            "alert_name": alert.name,
                            "message": message,
                            "value": float(latest_exceeded),
                            "timestamp": latest_timestamp.isoformat()
                        })
            
            # Check spike alert
            elif alert.alert_type == "spike":
                mean_val = float(series.mean())
                std_val = float(series.std())
                if std_val > 0:
                    z_scores = np.abs((series - mean_val) / std_val)
                    spikes = z_scores > alert.spike_threshold
                    if spikes.any():
                        latest_spike_idx = series.index[spikes][-1]
                        latest_spike_value = series.loc[latest_spike_idx]
                        latest_timestamp = fdf.loc[latest_spike_idx, "Timestamp"]
                        z_score = float(z_scores.loc[latest_spike_idx])
                        
                        message = f"{alert.name}: {alert.attribute} spike detected (value: {latest_spike_value:.2f}, z-score: {z_score:.2f})"
                        if alert.appliance:
                            message += f" for {alert.appliance}"
                        
                        notification = AlertNotification(
                            alert_id=alert.id,
                            message=message,
                            value=float(latest_spike_value),
                            timestamp=latest_timestamp.isoformat()
                        )
                        alerts_store.add_notification(sid, notification)
                        
                        # Send email if enabled
                        if alert.send_email:
                            email_recipient = alert.email_to or EMAIL_TO
                            if email_recipient:
                                success, error_msg = send_email_notification(email_recipient, alert.name, message)
                                if not success:
                                    logger.warning(f"Failed to send email alert: {error_msg}")
                        
                        alert.last_triggered = latest_timestamp.isoformat()
                        alert.trigger_count += 1
                        triggered.append({
                            "alert_id": alert.id,
                            "alert_name": alert.name,
                            "message": message,
                            "value": float(latest_spike_value),
                            "timestamp": latest_timestamp.isoformat()
                        })
            
            # Check anomaly alert (using Isolation Forest-like approach)
            elif alert.alert_type == "anomaly":
                if len(series) < 10:
                    continue
                # Simple anomaly detection: values beyond 3 standard deviations
                mean_val = float(series.mean())
                std_val = float(series.std())
                if std_val > 0:
                    anomalies = np.abs(series - mean_val) > (3 * std_val)
                    if anomalies.any():
                        latest_anomaly_idx = series.index[anomalies][-1]
                        latest_anomaly_value = series.loc[latest_anomaly_idx]
                        latest_timestamp = fdf.loc[latest_anomaly_idx, "Timestamp"]
                        
                        message = f"{alert.name}: Anomaly detected in {alert.attribute} (value: {latest_anomaly_value:.2f})"
                        if alert.appliance:
                            message += f" for {alert.appliance}"
                        
                        notification = AlertNotification(
                            alert_id=alert.id,
                            message=message,
                            value=float(latest_anomaly_value),
                            timestamp=latest_timestamp.isoformat()
                        )
                        alerts_store.add_notification(sid, notification)
                        
                        # Send email if enabled
                        if alert.send_email:
                            email_recipient = alert.email_to or EMAIL_TO
                            if email_recipient:
                                success, error_msg = send_email_notification(email_recipient, alert.name, message)
                                if not success:
                                    logger.warning(f"Failed to send email alert: {error_msg}")
                        
                        alert.last_triggered = latest_timestamp.isoformat()
                        alert.trigger_count += 1
                        triggered.append({
                            "alert_id": alert.id,
                            "alert_name": alert.name,
                            "message": message,
                            "value": float(latest_anomaly_value),
                            "timestamp": latest_timestamp.isoformat()
                        })
        
        except Exception as e:
            logger.error(f"Error checking alert {alert.id}: {str(e)}")
            continue
    
    return jsonify({
        "triggered": triggered,
        "checked": len(enabled_alerts)
    })

@app.route("/api/alerts/notifications", methods=["GET", "POST", "DELETE"])
def api_alerts_notifications():
    """Get, mark as read, or clear notifications."""
    sid = get_session_id()
    
    if request.method == "GET":
        limit = int(request.args.get("limit", 50))
        notifications = alerts_store.get_notifications(sid, limit)
        return jsonify([n.to_dict() for n in notifications])
    
    elif request.method == "POST":
        data = request.get_json(force=True) or {}
        action = data.get("action")
        if action == "mark_read":
            notification_id = data.get("notification_id")
            if notification_id:
                alerts_store.mark_notification_read(sid, notification_id)
            else:
                alerts_store.mark_all_read(sid)
            return jsonify({"status": "ok"})
        return jsonify({"error": "Invalid action"}), 400
    
    elif request.method == "DELETE":
        alerts_store.clear_notifications(sid)
        return jsonify({"status": "cleared"})

@app.route("/api/email/send", methods=["POST"])
def api_email_send():
    """Send a test email message."""
    data = request.get_json(force=True) or {}
    email_to = data.get("email_to", "").strip()
    subject = data.get("subject", "Test Email from Energy Monitor").strip()
    message = data.get("message", "").strip()
    
    if not email_to:
        # Use default email if configured
        if EMAIL_TO:
            email_to = EMAIL_TO
        else:
            return jsonify({"success": False, "error": "Email address is required"}), 400
    
    if not message:
        return jsonify({"success": False, "error": "Message is required"}), 400
    
    # Validate email format (basic check)
    if '@' not in email_to or '.' not in email_to:
        return jsonify({"success": False, "error": "Invalid email address format"}), 400
    
    # Send email (is_test=True to skip "Energy Alert:" prefix)
    success, error_message = send_email_notification(email_to, subject, message, is_test=True)
    
    if success:
        return jsonify({"success": True, "message": "Email sent successfully"})
    else:
        return jsonify({"success": False, "error": error_message}), 500



    def energy_total_kwh(frame: pd.DataFrame) -> float:
        # For per-appliance totals, prefer integrating Power to avoid accidentally using a whole-house cumulative meter
        if "Power" in frame.columns:
            p = pd.to_numeric(frame["Power"], errors="coerce").fillna(0.0)
            dt_h = infer_dt_hours(frame)
            if dt_h > 0:
                med = float(np.median(p)) if len(p) else 0.0
                power_kw = p / 1000.0 if med > 10 else p
                return float((power_kw * dt_h).sum())
        # Fallback: if only Energy is present, treat it as per-interval kWh and sum (do not use last-first within groups)
        if "Energy" in frame.columns:
            return float(pd.to_numeric(frame["Energy"], errors="coerce").fillna(0.0).sum())
        return 0.0

    rows = []
    for ap, g in fdf.groupby("Appliance"):
        e = energy_total_kwh(g)
        rows.append({
            "appliance": str(ap),
            "energy": float(e),
            "cost": float(e * uc)
        })
    rows.sort(key=lambda r: r["energy"], reverse=True)
    return jsonify({"rows": rows, "unit_cost": uc})




@app.route("/predict")
def predict_page():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None or len(df) == 0:
        flash("Please upload data first", "warning")
        return redirect(url_for("upload"))
    return render_template("predict.html", models=MODELS)


@app.route("/api/predict", methods=["POST"]) 
def api_predict():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None:
        return jsonify({"error": "no_data"}), 400

    req = request.get_json(force=True)
    model_id = req.get("model", "auto")
    target = "Energy"
    appliance = req.get("appliance")
    start = req.get("start")
    end = req.get("end")
    unit_cost = req.get("unit_cost")  # cost per kWh (float)

    fdf = filter_dataframe(df, appliance=appliance, start=start, end=end)
    if target not in fdf.columns:
        return jsonify({"error": f"Target '{target}' not in columns"}), 400

    # Helper to align timestamps when using a test split (classic models)
    def tail_timestamps_for_length(frame: pd.DataFrame, length: int):
        if length <= 0:
            return []
        return frame.iloc[-length:]["Timestamp"].astype(str).tolist()

    # Energy helpers
    def infer_dt_hours(frame: pd.DataFrame) -> float:
        try:
            ts = pd.to_datetime(frame["Timestamp"])  # already datetime but safe
            deltas = ts.diff().dropna().dt.total_seconds()
            if len(deltas) == 0:
                return 0.0
            sec = float(deltas.median())
            return max(sec / 3600.0, 0.0)
        except Exception:
            return 0.0

    def looks_cumulative(series: pd.Series) -> bool:
        s = pd.to_numeric(series, errors="coerce").dropna()
        if len(s) < 3:
            return False
        diffs = s.diff().dropna()
        nonneg_ratio = np.mean(diffs >= -1e-9)
        return nonneg_ratio > 0.95  # mostly non-decreasing

    def energy_total_kwh(frame: pd.DataFrame) -> float:
        # 1) If Energy column exists and looks cumulative, use last-first
        if "Energy" in frame.columns:
            s = pd.to_numeric(frame["Energy"], errors="coerce").dropna()
            if len(s) > 1 and looks_cumulative(s):
                delta = float(s.iloc[-1] - s.iloc[0])
                if delta >= 0:
                    return delta
        # 2) Else compute from Power if available
        if "Power" in frame.columns:
            p = pd.to_numeric(frame["Power"], errors="coerce").fillna(0.0)
            dt_h = infer_dt_hours(frame)
            if dt_h > 0:
                # Heuristic: if median power > 10, assume Watts; else kW
                med = float(np.median(p)) if len(p) else 0.0
                power_kw = p / 1000.0 if med > 10 else p
                return float((power_kw * dt_h).sum())
        # 3) Fallback to sum of Energy if present (assumed already in kWh per row)
        if "Energy" in frame.columns:
            return float(pd.to_numeric(frame["Energy"], errors="coerce").fillna(0.0).sum())
        return 0.0

    # Pre-build engineered dataset once (used by all models for speed), with caching
    last_ts = str(fdf["Timestamp"].iloc[-1]) if len(fdf) else ""
    cache_key = (get_session_id(), appliance or "", start or "", end or "", len(fdf), last_ts)
    cache_entry = ENGINEERED_CACHE.get(cache_key)
    if cache_entry is not None:
        X_all, y_all = cache_entry
    else:
        X_all, y_all = build_energy_dataset(fdf)
        ENGINEERED_CACHE[cache_key] = (X_all, y_all)

    # Run a single model id and return dict with results
    def run_model(mid: str):
        if mid in ("linear", "rf", "gboost", "xgb", "catboost"):
            # Try cached fitted estimator for this dataset slice
            model_ckey = (cache_key, mid, len(X_all))
            try:
                y_true, y_pred, fitted_model, feat_names = fit_predict_cached(X_all, y_all, mid, cache_key, MODEL_CACHE)
            except Exception:
                y_true, y_pred = classic_train_predict_prepared(X_all, y_all, mid)
                fitted_model, feat_names = None, list(X_all.columns)
            x = tail_timestamps_for_length(fdf, len(y_true))
        else:
            # Fallback: naive mean baseline
            y_true = fdf[target].astype(float).values
            y_pred = np.full_like(y_true, float(np.nanmean(y_true)) if len(y_true) else 0.0)
            x = fdf["Timestamp"].astype(str).tolist()
            fitted_model, feat_names = None, []
        m = classic_metrics(y_true.astype(float), y_pred.astype(float))
        # Anomalies via robust z using MAD
        anomalies = []
        try:
            if len(y_true) and len(y_pred):
                y_t = np.asarray(y_true, dtype=float)
                y_p = np.asarray(y_pred, dtype=float)
                resid = y_t - y_p
                med = np.nanmedian(resid)
                mad = np.nanmedian(np.abs(resid - med))
                denom = (mad * 1.4826) if mad > 0 else (np.nanstd(resid) + 1e-12)
                scores = np.abs(resid - med) / (denom if denom > 0 else 1e-12)
                k = int(min(10, len(scores)))
                top_idx = np.argsort(-scores)[:k]
                for i in top_idx:
                    anomalies.append({
                        "t": x[i] if i < len(x) else None,
                        "actual": float(y_t[i]),
                        "pred": float(y_p[i]),
                        "residual": float(resid[i]),
                        "score": float(scores[i]),
                    })
        except Exception:
            anomalies = []
        # Feature importance / coefficients
        importances = None
        try:
            if fitted_model is not None:
                if hasattr(fitted_model, "feature_importances_"):
                    vals = np.asarray(getattr(fitted_model, "feature_importances_"), dtype=float)
                    importances = sorted([
                        {"name": feat_names[i], "value": float(vals[i])}
                        for i in range(min(len(vals), len(feat_names)))
                    ], key=lambda d: abs(d["value"]), reverse=True)[:10]
                elif hasattr(fitted_model, "coef_"):
                    coef = np.asarray(getattr(fitted_model, "coef_"), dtype=float)
                    if coef.ndim > 1:
                        coef = coef.ravel()
                    importances = sorted([
                        {"name": feat_names[i], "value": float(coef[i])}
                        for i in range(min(len(coef), len(feat_names)))
                    ], key=lambda d: abs(d["value"]), reverse=True)[:10]
        except Exception:
            importances = None
        # Summaries will be computed on the evaluation (test) window to match predictions
        # Identify the test window frame based on y_true length
        eval_len = len(y_true)
        eval_frame = fdf.tail(eval_len) if eval_len > 0 else fdf.iloc[0:0]
        eval_start = str(eval_frame["Timestamp"].iloc[0]) if eval_len > 0 else None
        eval_end = str(eval_frame["Timestamp"].iloc[-1]) if eval_len > 0 else None
        # Full series used to plot train vs test
        x_all_full = fdf["Timestamp"].astype(str).tolist()
        y_all_full = fdf[target].astype(float).tolist()
        test_start_index = max(0, len(fdf) - eval_len)
        actual_total_energy = energy_total_kwh(eval_frame)
        predicted_total_energy = None
        # 1) If predicting Energy directly (our engineered target is per-interval kWh)
        if target == "Energy" and len(y_pred):
            predicted_total_energy = float(np.nansum(y_pred))
        # 1b) If predicting Power, convert to energy over the test window
        if predicted_total_energy is None and target == "Power" and len(y_pred):
            test_len = len(y_pred)
            test_frame = fdf.tail(test_len)
            dt_h = infer_dt_hours(test_frame)
            if dt_h > 0:
                # Heuristic units W vs kW based on median of observed Power in the same window
                p_obs = pd.to_numeric(test_frame["Power"], errors="coerce").fillna(0.0) if "Power" in test_frame.columns else pd.Series([0])
                med = float(np.median(p_obs)) if len(p_obs) else 0.0
                power_kw_pred = np.array(y_pred, dtype=float) / 1000.0 if med > 10 else np.array(y_pred, dtype=float)
                predicted_total_energy = float((power_kw_pred * dt_h).sum())
        # 2) Otherwise, learn simple linear mapping from target to Energy on aligned test window
        test_len = len(y_true)
        if test_len > 0:
            test_idx = fdf.index[-test_len:]
            # Predict Energy from target
            if predicted_total_energy is None and "Energy" in fdf.columns:
                try:
                    X_te = fdf.loc[test_idx, target].astype(float).values.reshape(-1, 1)
                    y_te_energy = fdf.loc[test_idx, "Energy"].astype(float).values
                    if np.isfinite(X_te).all() and np.isfinite(y_te_energy).all():
                        reg_e = LinearRegression()
                        reg_e.fit(X_te, y_te_energy)
                        pred_energy_series = reg_e.predict(np.array(y_pred, dtype=float).reshape(-1, 1))
                        predicted_total_energy = float(np.nansum(pred_energy_series))
                except Exception:
                    pass
        # Unit cost: default to 8 if not provided, do not infer from dataset
        try:
            uc = float(unit_cost) if unit_cost is not None and str(unit_cost).strip() != "" else 8.0
        except Exception:
            uc = 8.0
        # Costs computed strictly from energy and unit cost on the same evaluation window
        actual_estimated_cost = float(actual_total_energy * uc) if (actual_total_energy is not None) else None
        predicted_estimated_cost = float(predicted_total_energy * uc) if (predicted_total_energy is not None) else None

        summaries = {
            "actual_total_energy": actual_total_energy,
            "predicted_total_energy": predicted_total_energy,
            "unit_cost": uc,
            "actual_estimated_cost": actual_estimated_cost,
            "predicted_estimated_cost": predicted_estimated_cost,
            "count": int(len(fdf))
        }
        return {"model": mid, "target": target, "x": x, "y_true": y_true.tolist(), "y_pred": y_pred.tolist(), "metrics": m, "summaries": summaries, "anomalies": anomalies, "importances": importances, "eval_start": eval_start, "eval_end": eval_end, "x_all": x_all_full, "y_all": y_all_full, "test_start_index": int(test_start_index)}

    candidate_models = list(CANDIDATE_MODEL_IDS)
    results = {}

    if model_id == "auto":
        # Evaluate all models and pick the best by RMSE
        for mid in candidate_models:
            results[mid] = run_model(mid)
        # pick best by RMSE (lower is better); if RMSE None, treat as inf
        def rmse_or_inf(m):
            v = results[m]["metrics"].get("RMSE")
            return v if isinstance(v, (int, float)) else float("inf")
        best = min(candidate_models, key=rmse_or_inf)
        best_payload = results[best]
        best_payload["best_model"] = best
        best_payload["metrics_all"] = {k: v["metrics"] for k, v in results.items()}
        best_payload["summaries_all"] = {k: v.get("summaries") for k, v in results.items()}
        return jsonify(_sanitize_for_json(best_payload))
    else:
        # Run requested model and also compute best model summary in background for display
        selected_payload = run_model(model_id)
        for mid in candidate_models:
            if mid not in results:
                results[mid] = run_model(mid)
        def rmse_or_inf2(m):
            v = results[m]["metrics"].get("RMSE")
            return v if isinstance(v, (int, float)) else float("inf")
        best = min(candidate_models, key=rmse_or_inf2)
        selected_payload["best_model"] = best
        selected_payload["metrics_all"] = {k: v["metrics"] for k, v in results.items()}
        selected_payload["summaries_all"] = {k: v.get("summaries") for k, v in results.items()}
        return jsonify(_sanitize_for_json(selected_payload))

@app.route("/api/realtime/latest", methods=["GET"])
def api_realtime_latest():
    sid = get_session_id()
    df = data_store.get_dataframe(sid)
    if df is None or len(df) == 0:
        return jsonify({"error": "No data available"}), 400
    last_idx = int(request.args.get("idx", 0))
    count = int(request.args.get("count", 1))
    df_sorted = df.sort_values("Timestamp")
    if last_idx < 0:
        last_idx = 0
    if last_idx >= len(df_sorted):
        return jsonify({"done": True, "data": []})
    rows = df_sorted.iloc[last_idx:last_idx+count]
    result = rows.to_dict(orient="records")
    return jsonify({"data": result, "next_idx": last_idx+count, "done": (last_idx+count)>=len(df_sorted)})

# Removed /api/live-simulate/predict endpoint

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
