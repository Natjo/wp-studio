fn main() {
    let attributes = tauri_build::Attributes::new()
        .app_manifest(tauri_build::AppManifest::new().commands(&["studio_request", "open_destination", "set_wordpress", "set_notification", "choose_site_update", "choose_site_import"]));
    tauri_build::try_build(attributes).expect("Configuration Tauri invalide");
}
