<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local' || getenv('STUDIO_SANITIZE') !== '1') throw new RuntimeException('Copie de nettoyage uniquement.');
global $wpdb;
$profile = json_decode(file_get_contents(getenv('STUDIO_NATIVE_STATE') . '/wordpress-profile.json'),true,512,JSON_THROW_ON_ERROR);
$allowed = ['siteurl','home','blogname','blogdescription','blog_public','show_on_front','page_on_front','page_for_posts','permalink_structure',
 'posts_per_page','timezone_string','date_format','time_format','WPLANG','blog_charset','html_type','template','stylesheet','current_theme',
 'active_plugins','db_version','initial_db_version','uploads_use_yearmonth_folders','thumbnail_size_w','thumbnail_size_h','thumbnail_crop',
 'medium_size_w','medium_size_h','large_size_w','large_size_h','site_icon','sidebars_widgets','category_base','tag_base','wp_page_for_privacy_policy',
 'icl_sitepress_settings','icl_admin_option_names','_icl_admin_option_names','_icl_admin_option_id_names','wpml_language_switcher',
 'wpml_language_switcher_template_objects','wpml_st_blog_name_and_description_string_ids','wpml_st_blog_name_and_description_translations',
 'wpseo','wpseo_titles','wpseo_social','wpseo_taxonomy_meta','wp_webp_disabled_sizes','wp_webp_profile','wp_static_hidden_post_types'];
$allowed[] = $wpdb->prefix.'user_roles'; $allowed[]='theme_mods_'.$profile['theme'];
function studio_scrub_value($value) {
    if (is_object($value)) return null;
    if (!is_array($value)) return $value;
    foreach ($value as $key=>$child) {
        if (is_string($key) && preg_match('/password|secret|token|api[_-]?key|licen[cs]e|access[_-]?key|site[_-]?key|site[_-]?id|registration|account|tracking|telemetry|subscription/i',$key)) unset($value[$key]);
        else $value[$key]=studio_scrub_value($child);
    }
    return $value;
}
foreach ($wpdb->get_results("SELECT option_name, option_value FROM {$wpdb->options}",ARRAY_A) as $row) {
    $name=$row['option_name'];
    $editorial=preg_match('/^_?options_/', $name) || str_starts_with($name,'widget_');
    if ((!in_array($name,$allowed,true) && !$editorial) || preg_match('/password|secret|token|api[_-]?key|licen[cs]e/i',$name)) {delete_option($name);continue;}
    // These are serialized WPML display objects, not accounts or credentials.
    // Keeping their types is required by WPML_LS_Settings::get_active_slots().
    if (in_array($name, ['wpml_language_switcher','wpml_language_switcher_template_objects'], true)) continue;
    update_option($name,studio_scrub_value(maybe_unserialize($row['option_value'])));
}
foreach ([$wpdb->users,$wpdb->usermeta,$wpdb->comments,$wpdb->commentmeta] as $table) $wpdb->query("DELETE FROM `$table`");
$wpdb->query("UPDATE {$wpdb->posts} SET post_author=0");
$wpdb->query("DELETE FROM {$wpdb->postmeta} WHERE meta_key IN ('_edit_lock','_edit_last')");
// Translation delivery/account logs are not editorial translations.
foreach ($wpdb->get_col('SHOW TABLES') as $table) {
    if (!str_starts_with($table,$wpdb->prefix)) throw new RuntimeException('Table étrangère refusée.');
    $suffix=substr($table,strlen($wpdb->prefix));
    if (preg_match('/^icl_.*(?:handshake|log|background_task|translation_downloads|translate_job|translation_status|translation_batches|translate_unsolvable_jobs|edit_entries|edit_state)$/',$suffix)) $wpdb->query("DELETE FROM `$table`");
}
if ($wpdb->last_error) throw new RuntimeException('Nettoyage SQL non confirmé.');
wp_cache_flush();
WP_CLI::success('Copie privée nettoyée.');
