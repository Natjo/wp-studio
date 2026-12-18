use serde::Deserialize;
use tauri::{Manager, Webview};
use std::sync::Mutex;

static CURRENT: Mutex<Option<Notice>> = Mutex::new(None);

#[derive(Clone, Deserialize, serde::Serialize)]
#[serde(deny_unknown_fields)]
pub struct Notice {
    id: String,
    message: String,
    error: bool,
    expires: f64,
}

#[tauri::command]
pub async fn set_notification(window: Webview, notice: Option<Notice>) -> Result<(), String> {
    super::trusted(&window)?;
    if notice.as_ref().is_some_and(|n| n.message.len() > 32768 || n.id.len() > 100 || !n.expires.is_finite()) {
        return Err("Notification invalide".into());
    }
    *CURRENT.lock().map_err(|_| "Notification indisponible")? = notice;
    for (label, view) in window.app_handle().webviews() {
        if label == "wordpress" || label.starts_with("wordpress-site-") {
            apply(&view)?;
        }
    }
    Ok(())
}

pub fn apply(view: &Webview) -> Result<(), String> {
    let notice = CURRENT.lock().map_err(|_| "Notification indisponible")?.clone();
    // Only text and fixed local styling enter the unprivileged admin view.
    // No new webview permissions or navigation are needed.
    let script = format!("{}\nwindow.studioNotice({}, {});", include_str!("../../src/notification.js"),
        serde_json::to_string(&notice).map_err(|_| "Notification invalide")?,
        serde_json::to_string(include_str!("../../src/notification.css")).unwrap());
    view.eval(&script).map_err(|_| "Notification indisponible".into())
}
