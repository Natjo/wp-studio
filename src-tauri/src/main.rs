#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::{json, Value};
use std::{path::PathBuf, process::Command};
use tauri::{Listener, Webview, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::DialogExt;
mod wordpress;
mod notification;

fn root() -> PathBuf { PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap().to_path_buf() }

fn engine_python() -> Command {
    let mut command = Command::new(option_env!("STUDIO_PYTHON").unwrap_or("python3"));
    // Fixed application resource, never a path supplied by the web UI or package.
    if let Ok(executable) = std::env::current_exe() {
        if let Some(contents) = executable.parent().and_then(|path| path.parent()) {
            let engine = contents.join("Resources/engine");
            if engine.join("bundle.json").is_file() { command.env("STUDIO_NATIVE_ENGINE_DIR", engine); }
        }
    }
    command
}

fn trusted(window: &Webview) -> Result<(), String> {
    let url = window.url().map_err(|_| "Fenêtre indisponible")?;
    if window.label() != "main" || url.host_str() != Some("localhost") || url.scheme() != "tauri" {
        return Err("Origine non autorisée".into());
    }
    Ok(())
}

fn bridge(action: &str, payload: &Value) -> Result<Value, String> {
    if !["state", "job", "select_site", "install_site", "discard_site_import", "refresh", "prepare", "publish", "rollback", "start", "stop", "link", "inspect_update", "install_update", "undo_update", "recover_update", "migrate_runtime", "cloud_refresh", "cloud_select_zone", "cloud_early_hints", "set_html_minify"].contains(&action) || !payload.is_object() {
        return Err("Action non autorisée".into());
    }
    let encoded = STANDARD.encode(serde_json::to_vec(payload).map_err(|_| "Paramètres invalides")?);
    let output = engine_python()
        .arg(root().join("scripts/studio_bridge.py")).args(["request", action, "--payload", &encoded])
        .current_dir(root()).env("PATH", "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin")
        .output().map_err(|_| "Le moteur local de Studio ne répond pas")?;
    serde_json::from_slice(&output.stdout).map_err(|_| "Réponse du moteur local indisponible".into())
}

#[tauri::command]
async fn choose_site_update(window: Webview, app: tauri::AppHandle, site_id: Option<String>) -> Result<Value, String> {
    trusted(&window)?;
    tauri::async_runtime::spawn_blocking(move || {
        let identity = bridge("link", &json!({"target":"admin", "site_id":site_id}))?;
        let project = identity.get("data").and_then(|value| value.get("site_id")).and_then(Value::as_str).ok_or("Projet indisponible")?;
        let selected = app.dialog().file().set_title("Installer une évolution du site")
            .add_filter("Paquet du site", &["wpstudio"]).blocking_pick_file();
        let Some(selected) = selected else { return Ok(json!({"ok": true, "data": null})); };
        let path = selected.into_path().map_err(|_| "Fichier local requis")?;
        // The OS chooser supplies this path; the frontend receives only an opaque token.
        let output = engine_python()
            .arg(root().join("scripts/studio_bridge.py")).arg("stage-package").arg(path).args(["--site-id", project])
            .current_dir(root()).env("PATH", "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin")
            .output().map_err(|_| "Lecture du paquet impossible")?;
        serde_json::from_slice(&output.stdout).map_err(|_| "Paquet incompatible ou non signé par l’agence du projet".into())
    }).await.map_err(|_| "Sélection interrompue".to_string())?
}

#[tauri::command]
async fn choose_site_import(window: Webview, app: tauri::AppHandle) -> Result<Value, String> {
    trusted(&window)?;
    tauri::async_runtime::spawn_blocking(move || {
        let selected=app.dialog().file().set_title("Ajouter un site")
            .add_filter("Site WordPress signé", &["wpstudio"]).blocking_pick_file();
        let Some(selected)=selected else {return Ok(json!({"ok":true,"data":null}));};
        let path=selected.into_path().map_err(|_| "Fichier local requis")?;
        let output=engine_python()
            .arg(root().join("scripts/studio_bridge.py")).arg("stage-site-package").arg(path)
            .current_dir(root()).env("PATH","/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin")
            .output().map_err(|_| "Lecture du paquet impossible")?;
        serde_json::from_slice(&output.stdout).map_err(|_| "Paquet initial incompatible ou non signé par une agence approuvée".into())
    }).await.map_err(|_| "Sélection interrompue".to_string())?
}

#[tauri::command]
async fn studio_request(window: Webview, action: String, payload: Value) -> Result<Value, String> {
    trusted(&window)?;
    tauri::async_runtime::spawn_blocking(move || bridge(&action, &payload)).await.map_err(|_| "Opération interrompue".to_string())?
}

fn destination_allowed(target: &str, parsed: &tauri::Url, data: &Value) -> bool {
    if !parsed.username().is_empty() || parsed.password().is_some() { return false; }
    match target {
        "admin" | "local" => parsed.scheme() == "http" && parsed.host_str() == Some("127.0.0.1") && parsed.port().is_some(),
        "public" => parsed.scheme() == "https" && data.get("public_origin").and_then(Value::as_str) == Some(parsed.as_str().trim_end_matches('/')),
        "cloudflare" => parsed.scheme() == "https" && parsed.host_str() == Some("dash.cloudflare.com")
            && data.get("cloudflare_account_id").and_then(Value::as_str).is_some_and(|account|
                parsed.path_segments().and_then(|mut segments| segments.next()) == Some(account)),
        _ => false,
    }
}

#[tauri::command]
async fn open_destination(window: Webview, target: String, site_id: Option<String>) -> Result<(), String> {
    trusted(&window)?;
    if !["admin", "local", "public", "cloudflare"].contains(&target.as_str()) { return Err("Destination refusée".into()); }
    tauri::async_runtime::spawn_blocking(move || {
        let response = bridge("link", &json!({"target": target, "site_id":site_id}))?;
        let data = response.get("data").ok_or("Destination indisponible")?;
        let url = data.get("url").and_then(Value::as_str).ok_or("Destination indisponible")?;
        let parsed = tauri::Url::parse(url).map_err(|_| "Destination invalide")?;
        if !destination_allowed(&target, &parsed, data) { return Err("Destination refusée".into()); }
        let status = Command::new("/usr/bin/open").arg(url).status().map_err(|_| "Ouverture impossible")?;
        if !status.success() { return Err("Ouverture impossible".into()); }
        Ok(())
    }).await.map_err(|_| "Opération interrompue".to_string())?
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .invoke_handler(tauri::generate_handler![studio_request, open_destination, wordpress::set_wordpress, notification::set_notification, choose_site_update, choose_site_import])
        .setup(|app| {
            // Development smoke evidence: only a fixed diagnostic file, no extra IPC command.
            if cfg!(debug_assertions) && std::env::var("STUDIO_SMOKE_TEST").as_deref() == Ok("1") {
                app.listen("studio:ready", |event| {
                    let folder = root().join(".local/studio");
                    if folder.is_dir() { let _ = std::fs::write(folder.join("native-smoke.json"), event.payload()); }
                });
            }
            let builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("WP Static Studio").inner_size(1280.0, 900.0).min_inner_size(880.0, 650.0);
            // Tauri's Visible style enables full-size content on macOS, placing
            // child webviews behind the title bar. Transparent keeps a separate
            // native title bar and confines every webview to the content area.
            #[cfg(target_os = "macos")]
            let builder = builder.title_bar_style(tauri::TitleBarStyle::Transparent);
            builder.on_navigation(|url| url.scheme() == "tauri" && url.host_str() == Some("localhost"))
                .on_page_load(|view, payload| {
                    if cfg!(debug_assertions) && (std::env::var("STUDIO_WORDPRESS_SMOKE").as_deref() == Ok("1")
                        || std::env::var("STUDIO_LAYOUT_SMOKE").as_deref() == Ok("1"))
                        && payload.event() == tauri::webview::PageLoadEvent::Finished {
                        let _ = view.eval("setTimeout(() => { location.hash = 'wordpress'; }, 1000)");
                    }
                })
                .build()?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Impossible de démarrer WP Static Studio");
}

#[cfg(test)]
mod destination_tests {
    use super::*;
    #[test]
    fn external_links_follow_the_selected_sites_destination() {
        let data = json!({"public_origin":"https://second.example.com", "cloudflare_account_id":"account-b"});
        assert!(destination_allowed("public", &tauri::Url::parse("https://second.example.com").unwrap(), &data));
        assert!(!destination_allowed("public", &tauri::Url::parse("https://other.example.com").unwrap(), &data));
        assert!(!destination_allowed("public", &tauri::Url::parse("https://second.example.com/other").unwrap(), &data));
        assert!(destination_allowed("cloudflare", &tauri::Url::parse("https://dash.cloudflare.com/account-b/example.com").unwrap(), &data));
        assert!(!destination_allowed("cloudflare", &tauri::Url::parse("https://dash.cloudflare.com/account-b-other").unwrap(), &data));
        assert!(!destination_allowed("cloudflare", &tauri::Url::parse("https://dash.cloudflare.com/account-a").unwrap(), &data));
        assert!(!destination_allowed("admin", &tauri::Url::parse("https://second.example.com").unwrap(), &data));
        assert!(!destination_allowed("public", &tauri::Url::parse("https://user:pass@second.example.com").unwrap(), &data));
    }
}
