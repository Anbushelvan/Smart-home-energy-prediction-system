from typing import Optional, List, Dict
from datetime import datetime
import uuid

class Alert:
    def __init__(self, alert_type: str, name: str, threshold: float = None, 
                 attribute: str = "Energy", appliance: str = None, 
                 enabled: bool = True, spike_threshold: float = 2.5,
                 send_email: bool = True, email_to: str = None):
        self.id = str(uuid.uuid4())
        self.alert_type = alert_type  # "threshold", "spike", "anomaly"
        self.name = name
        self.threshold = threshold
        self.attribute = attribute
        self.appliance = appliance
        self.enabled = enabled
        self.spike_threshold = spike_threshold  # For spike detection (z-score)
        self.send_email = send_email
        self.email_to = email_to
        self.created_at = datetime.now().isoformat()
        self.last_triggered = None
        self.trigger_count = 0

    def to_dict(self):
        return {
            "id": self.id,
            "alert_type": self.alert_type,
            "name": self.name,
            "threshold": self.threshold,
            "attribute": self.attribute,
            "appliance": self.appliance,
            "enabled": self.enabled,
            "spike_threshold": self.spike_threshold,
            "send_email": self.send_email,
            "email_to": self.email_to,
            "created_at": self.created_at,
            "last_triggered": self.last_triggered,
            "trigger_count": self.trigger_count
        }

class AlertNotification:
    def __init__(self, alert_id: str, message: str, value: float, timestamp: str):
        self.id = str(uuid.uuid4())
        self.alert_id = alert_id
        self.message = message
        self.value = value
        self.timestamp = timestamp
        self.read = False

    def to_dict(self):
        return {
            "id": self.id,
            "alert_id": self.alert_id,
            "message": self.message,
            "value": self.value,
            "timestamp": self.timestamp,
            "read": self.read
        }

class AlertsStore:
    def __init__(self):
        self._alerts = {}  # {sid: [Alert, ...]}
        self._notifications = {}  # {sid: [AlertNotification, ...]}

    def get_alerts(self, sid: str) -> List[Alert]:
        return self._alerts.get(sid, [])

    def add_alert(self, sid: str, alert: Alert) -> Alert:
        if sid not in self._alerts:
            self._alerts[sid] = []
        self._alerts[sid].append(alert)
        return alert

    def update_alert(self, sid: str, alert_id: str, updates: Dict) -> Optional[Alert]:
        alerts = self.get_alerts(sid)
        for alert in alerts:
            if alert.id == alert_id:
                for key, value in updates.items():
                    if hasattr(alert, key):
                        setattr(alert, key, value)
                return alert
        return None

    def delete_alert(self, sid: str, alert_id: str) -> bool:
        alerts = self.get_alerts(sid)
        for i, alert in enumerate(alerts):
            if alert.id == alert_id:
                alerts.pop(i)
                return True
        return False

    def get_notifications(self, sid: str, limit: int = 50) -> List[AlertNotification]:
        notifications = self._notifications.get(sid, [])
        return sorted(notifications, key=lambda n: n.timestamp, reverse=True)[:limit]

    def add_notification(self, sid: str, notification: AlertNotification):
        if sid not in self._notifications:
            self._notifications[sid] = []
        self._notifications[sid].append(notification)
        # Keep only last 100 notifications per session
        if len(self._notifications[sid]) > 100:
            self._notifications[sid] = self._notifications[sid][-100:]

    def mark_notification_read(self, sid: str, notification_id: str) -> bool:
        notifications = self._notifications.get(sid, [])
        for notif in notifications:
            if notif.id == notification_id:
                notif.read = True
                return True
        return False

    def mark_all_read(self, sid: str):
        notifications = self._notifications.get(sid, [])
        for notif in notifications:
            notif.read = True

    def clear_notifications(self, sid: str):
        if sid in self._notifications:
            self._notifications[sid] = []

