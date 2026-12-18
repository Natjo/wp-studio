use serde::Deserialize;
use serde_json::{json, Value};
use std::{process::Command, sync::{Mutex, atomic::{AtomicU64, Ordering}}};
use tauri::{webview::{NewWindowResponse, PageLoadEvent}, LogicalPosition, LogicalSize, Manager, Rect, Webview, WebviewBuilder, WebviewUrl, WebviewWindowBuilder};

static VIEW_LOCK: Mutex<()> = Mutex::new(());
static POPUP_ID: AtomicU64 = AtomicU64::new(0);

#[derive(Clone, Copy, Deserialize)]
pub struct Bounds { x: f64, y: f64, width: f64, height: f64 }

fn bounds_valid(b: Bounds, size: LogicalSize<f64>) -> bool {
    [b.x, b.y, b.width, b.height].iter().all(|n| n.is_finite())
        && b.x >= 70.0 && b.y >= 0.0 && b.width >= 100.0 && b.height >= 100.0
        && b.x + b.width <= size.width + 1.0 && b.y + b.height <= size.height + 1.0
}

fn full_main_bounds(b: Bounds, size: LogicalSize<f64>) -> Bounds {
    Bounds { x: b.x, y: 0.0, width: size.width - b.x, height: size.height }
}

fn admin_route(url: &tauri::Url, origin: &tauri::Url) -> bool {
    url.origin() == origin.origin() && (url.path() == "/wp-login.php" || url.path() == "/wp-admin" || url.path().starts_with("/wp-admin/"))
}

fn browser_url(url: &tauri::Url) -> bool {
    matches!(url.scheme(), "http" | "https") && url.host_str().is_some() && url.username().is_empty() && url.password().is_none()
}

fn open_browser(url: &tauri::Url) {
    if browser_url(url) {
        if Command::new("/usr/bin/open").arg(url.as_str()).spawn().is_ok() && smoke_enabled() {
            let _ = std::fs::write(super::root().join(".local/studio/wordpress-preview-smoke.json"),
                json!({"external_browser": true, "path": url.path()}).to_string());
        }
    }
}

fn smoke_enabled() -> bool {
    cfg!(debug_assertions) && std::env::var("STUDIO_WORDPRESS_SMOKE").as_deref() == Ok("1")
}

fn view_label(site: &str) -> Result<String, String> {
    if site.is_empty() || site.len() > 63 || !site.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-') {
        return Err("Identité du site invalide".into());
    }
    Ok(if site == "lonsdale-starter-2027" { "wordpress".into() } else { format!("wordpress-site-{site}") })
}

fn profile_identifier(value: &str) -> Result<[u8; 16], String> {
    if value.len() != 32 || !value.is_ascii() { return Err("Profil WordPress invalide".into()); }
    let mut result = [0u8; 16];
    for (index, item) in result.iter_mut().enumerate() {
        *item = u8::from_str_radix(&value[index * 2..index * 2 + 2], 16).map_err(|_| "Profil WordPress invalide")?;
    }
    Ok(result)
}

fn hide_views(app: &tauri::AppHandle, except: Option<&str>) -> Result<(), String> {
    for (label, view) in app.webviews() {
        if (label == "wordpress" || label.starts_with("wordpress-")) && Some(label.as_str()) != except {
            view.hide().map_err(|_| "Vue indisponible")?;
        }
    }
    Ok(())
}

#[tauri::command]
pub async fn set_wordpress(window: Webview, visible: bool, bounds: Option<Bounds>, reload: bool, site_id: Option<String>) -> Result<Value, String> {
    super::trusted(&window)?;
    if !visible {
        let _guard = VIEW_LOCK.lock().map_err(|_| "Vue indisponible")?;
        hide_views(window.app_handle(), None)?;
        return Ok(json!({"visible": false}));
    }
    let b = bounds.ok_or("Dimensions manquantes")?;
    let native_window = window.window();
    let size = native_window.inner_size().map_err(|_| "Fenêtre indisponible")?
        .to_logical::<f64>(native_window.scale_factor().map_err(|_| "Fenêtre indisponible")?);
    if !bounds_valid(b, size) { return Err("Dimensions de la vue WordPress invalides".into()); }
    // The native content area is authoritative: a transient DOM layout must
    // never leave the embedded browser shorter than the window.
    let b = full_main_bounds(b, size);
    let response = tauri::async_runtime::spawn_blocking(move || super::bridge("link", &json!({"target": "admin", "site_id":site_id})))
        .await.map_err(|_| "Projet indisponible".to_string())??;
    let data = response.get("data").ok_or("Administration indisponible")?;
    let url = data.get("url").and_then(Value::as_str).ok_or("Administration indisponible")?;
    let project = data.get("site_id").and_then(Value::as_str).ok_or("Projet indisponible")?;
    let label = view_label(project)?;
    let profile = profile_identifier(data.get("wordpress_profile").and_then(Value::as_str).ok_or("Profil indisponible")?)?;
    let origin = tauri::Url::parse(url).map_err(|_| "URL invalide")?;
    if origin.scheme() != "http" || origin.host_str() != Some("127.0.0.1") || origin.port().is_none() || origin.path() != "/wp-admin/" {
        return Err("Administration non autorisée".into());
    }
    let _guard = VIEW_LOCK.lock().map_err(|_| "Vue indisponible")?;
    hide_views(window.app_handle(), Some(&label))?;
    if let Some(view) = window.app_handle().get_webview(&label) {
        view.set_bounds(Rect { position: LogicalPosition::new(b.x, b.y).into(), size: LogicalSize::new(b.width, b.height).into() }).map_err(|_| "Dimensions indisponibles")?;
        if reload { view.reload().map_err(|_| "Rechargement indisponible")?; }
        view.show().map_err(|_| "Vue indisponible")?;
    } else {
        let smoke_instance = data.get("instance").and_then(Value::as_str).ok_or("Copie locale indisponible")?.to_string();
        let navigation_origin = origin.clone();
        let parent_label = label.clone();
        let popup_origin = origin.clone();
        let app = window.app_handle().clone();
        let builder = WebviewBuilder::new(&label, WebviewUrl::External(origin))
            .auto_resize()
            // A separate persistent project profile on WKWebView (macOS 14+).
            .data_store_identifier(profile)
            .disable_drag_drop_handler()
            .on_navigation(move |url| {
                if smoke_enabled() && url.scheme() == "studio-wordpress-test" {
                    if let Some((_, data)) = url.query_pairs().find(|(key, _)| key == "data") {
                        if data.len() < 4096 && serde_json::from_str::<Value>(&data).is_ok() {
                            let _ = std::fs::write(super::root().join(".local/studio/wordpress-smoke.json"), data.as_bytes());
                        }
                    }
                    return false;
                }
                if url.as_str() == "about:blank" || admin_route(url, &navigation_origin) { return true; }
                open_browser(url);
                false
            })
            .on_new_window(move |url, features| {
                // Classic Editor previews submit a POST into a new browsing context.
                // Let an invisible, unprivileged context finish that POST, then send
                // its preview redirect to the browser. Navigating via GET would lose it.
                let preview_post = admin_route(&url, &popup_origin) && url.path() == "/wp-admin/post.php" && url.query().is_none();
                if preview_post || url.as_str() == "about:blank" {
                    let label = format!("wordpress-preview-{}", POPUP_ID.fetch_add(1, Ordering::Relaxed));
                    let close_label = label.clone();
                    let popup_app = app.clone();
                    let allowed_origin = popup_origin.clone();
                    let popup = WebviewWindowBuilder::new(&app, &label, WebviewUrl::External("about:blank".parse().unwrap()))
                        .window_features(features).visible(false)
                        .on_navigation(move |next| {
                            if next.as_str() == "about:blank" || (admin_route(next, &allowed_origin) && next.path() != "/wp-login.php") { return true; }
                            open_browser(next);
                            if let Some(window) = popup_app.get_webview_window(&close_label) { let _ = window.close(); }
                            false
                        }).build();
                    return match popup { Ok(window) => NewWindowResponse::Create { window }, Err(_) => NewWindowResponse::Deny };
                }
                if admin_route(&url, &popup_origin) {
                    if let Some(view) = app.get_webview(&parent_label) { let _ = view.navigate(url); }
                } else { open_browser(&url); }
                NewWindowResponse::Deny
            })
            .on_page_load(move |view, payload| {
                if payload.event() == PageLoadEvent::Finished { let _ = super::notification::apply(&view); }
                if smoke_enabled() && payload.event() == PageLoadEvent::Finished {
                    let password = std::fs::read_to_string(super::root().join(".local").join(&smoke_instance).join("admin-password")).unwrap_or_default();
                    if password.len() >= 24 {
                        let preview = std::env::var("STUDIO_PREVIEW_SMOKE").as_deref() == Ok("1");
                        let script = format!("window.__STUDIO_TEST_RUN={};window.__STUDIO_TEST_PREVIEW={};window.__STUDIO_TEST_PASSWORD={};\n{}", std::process::id(), preview, serde_json::to_string(password.trim()).unwrap(), include_str!("../../tests/wordpress-native.js"));
                        let _ = view.eval(&script);
                    }
                }
            });
        native_window.add_child(builder, LogicalPosition::new(b.x, b.y), LogicalSize::new(b.width, b.height))
            .map_err(|error| format!("Ouverture de WordPress impossible : {error}"))?;
    }
    if cfg!(debug_assertions) && std::env::var("STUDIO_LAYOUT_SMOKE").as_deref() == Ok("1") {
        if let Some(view) = window.app_handle().get_webview(&label) {
            if let Ok(actual) = view.bounds() {
                let factor = native_window.scale_factor().unwrap_or(1.0);
                let position = actual.position.to_logical::<f64>(factor);
                let measured = actual.size.to_logical::<f64>(factor);
                let _ = std::fs::write(super::root().join(".local/studio/wordpress-layout.json"), json!({
                    "window": {"width":size.width,"height":size.height},
                    "native_titlebar_height": native_window.outer_size().ok()
                        .map(|outer| outer.to_logical::<f64>(factor).height - size.height),
                    "view": {"x":position.x,"y":position.y,"width":measured.width,"height":measured.height},
                    "bottom_gap": size.height - position.y - measured.height,
                    "right_gap": size.width - position.x - measured.width
                }).to_string());
            }
        }
    }
    Ok(json!({"visible": true}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn projects_have_distinct_views_and_persistent_profiles() {
        assert_eq!(view_label("lonsdale-starter-2027").unwrap(), "wordpress");
        assert_ne!(view_label("site-a").unwrap(), view_label("site-b").unwrap());
        assert!(view_label("../escape").is_err());
        assert!(profile_identifier("invalid").is_err());
        let legacy = profile_identifier("73a71000000040008000000000000003").unwrap();
        assert_eq!(legacy, [0x73, 0xa7, 0x10, 0, 0, 0, 0x40, 0, 0x80, 0, 0, 0, 0, 0, 0, 3]);
        assert_ne!(legacy, profile_identifier("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa").unwrap());
    }
    #[test]
    fn navigation_keeps_only_this_projects_admin_inside() {
        let origin = tauri::Url::parse("http://127.0.0.1:65461/wp-admin/").unwrap();
        for path in ["/wp-admin/", "/wp-admin/post.php?post=1&action=edit", "/wp-login.php?redirect_to=x"] {
            assert!(admin_route(&origin.join(path).unwrap(), &origin));
        }
        for url in ["http://127.0.0.1:65461/?preview=true", "http://127.0.0.1:65461/", "http://127.0.0.1:8890/wp-admin/", "https://example.com/wp-admin/"] {
            assert!(!admin_route(&tauri::Url::parse(url).unwrap(), &origin));
        }
    }
    #[test]
    fn external_open_never_launches_files_or_custom_protocols() {
        for url in ["file:///etc/passwd", "javascript:alert(1)", "tauri://localhost", "https://user:pass@example.com/"] {
            assert!(!browser_url(&tauri::Url::parse(url).unwrap()));
        }
        assert!(browser_url(&tauri::Url::parse("http://127.0.0.1:65461/?preview=true").unwrap()));
    }
    #[test]
    fn child_bounds_cannot_cover_the_sidebar_or_leave_the_window() {
        let valid = Bounds { x: 270., y: 180., width: 900., height: 600. };
        let size = LogicalSize::new(1280., 900.);
        assert!(bounds_valid(valid, size));
        assert!(bounds_valid(Bounds { x: 228., y: 0., width: 1052., height: 900. }, size));
        for b in [Bounds { x: 0., ..valid }, Bounds { y: -1., ..valid }, Bounds { width: 5000., ..valid }, Bounds { height: f64::NAN, ..valid }] {
            assert!(!bounds_valid(b, size));
        }
    }
    #[test]
    fn temporary_dom_height_never_leaves_a_bottom_gap() {
        let b = full_main_bounds(Bounds { x: 228., y: 86., width: 1052., height: 814. }, LogicalSize::new(1280., 900.));
        assert_eq!(b.x, 228.);
        assert_eq!(b.y, 0.);
        assert_eq!(b.x + b.width, 1280.);
        assert_eq!(b.y + b.height, 900.);
    }
}
