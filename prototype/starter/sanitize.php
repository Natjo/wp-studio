<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_starter_fixture') !== '1' || getenv('STUDIO_SANITIZE') !== '1') {
    throw new RuntimeException('Nettoyage réservé à la copie temporaire explicitement marquée.');
}
global $wpdb;
// Test-only package policy, deliberately bounded to this starter fixture.
$allowed = ['siteurl', 'home', 'blogname', 'blogdescription', 'blog_public', 'show_on_front',
    'page_on_front', 'page_for_posts', 'permalink_structure', 'posts_per_page', 'timezone_string',
    'date_format', 'time_format', 'WPLANG', 'blog_charset', 'html_type', 'template', 'stylesheet', 'current_theme',
    'active_plugins', 'theme_mods_starterkit-lonsdale-2027', 'db_version', 'initial_db_version',
    'studio_starter_project', 'studio_starter_commit', 'studio_starter_fixture'];
$allowed[] = $wpdb->prefix . 'user_roles';
$placeholders = implode(',', array_fill(0, count($allowed), '%s'));
$wpdb->query($wpdb->prepare("DELETE FROM {$wpdb->options} WHERE option_name NOT IN ($placeholders)", ...$allowed));
foreach ([$wpdb->users, $wpdb->usermeta, $wpdb->comments, $wpdb->commentmeta] as $table) $wpdb->query("DELETE FROM `$table`");
$wpdb->query("UPDATE {$wpdb->posts} SET post_author = 0");
$wpdb->query("DELETE FROM {$wpdb->postmeta} WHERE meta_key IN ('_edit_lock', '_edit_last')");
// Refuse unrecognised metadata rather than shipping hidden plugin secrets.
$metadata = $wpdb->get_results("SELECT DISTINCT meta_key FROM {$wpdb->postmeta}", ARRAY_A);
foreach ($metadata as $row) {
    if (!preg_match('/^_?(?:studio_uuid|wp_attached_file|wp_attachment_metadata|wp_attachment_image_alt|wp_page_template|thumbnail_id|menu_item_.*|hub_post_type|hero-[a-z_-]+|strates(?:_.*)?|card(?:_.*)?)$/', $row['meta_key'])) {
        throw new RuntimeException('Métadonnée non autorisée : ' . $row['meta_key']);
    }
}
if ($wpdb->last_error) throw new RuntimeException('Le nettoyage SQL a échoué.');
wp_cache_flush();
WP_CLI::success('Copie nettoyée : comptes, sessions, commentaires et options hors liste retirés.');
