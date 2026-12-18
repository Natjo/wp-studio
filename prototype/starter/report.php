<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_starter_fixture') !== '1') throw new RuntimeException('Fixture Studio locale uniquement.');
$posts = get_posts(['post_type' => ['page', 'news', 'attachment', 'nav_menu_item'],
    'post_status' => ['publish', 'draft', 'private', 'inherit'], 'numberposts' => -1, 'orderby' => 'ID', 'order' => 'ASC']);
$entities = [];
foreach ($posts as $post) {
    $terms = [];
    foreach (get_object_taxonomies($post->post_type) as $taxonomy) {
        $values = wp_get_object_terms($post->ID, $taxonomy, ['fields' => 'ids']);
        if (is_wp_error($values)) throw new RuntimeException($values->get_error_message());
        sort($values);
        $terms[$taxonomy] = $values;
    }
    $meta = get_post_meta($post->ID);
    unset($meta['_edit_lock'], $meta['_edit_last']);
    foreach ($meta as $name => $values) $meta[$name] = array_map('maybe_unserialize', $values);
    ksort($meta);
    $entities[] = ['id' => $post->ID, 'uuid' => get_post_meta($post->ID, '_studio_uuid', true),
        'type' => $post->post_type, 'status' => $post->post_status, 'slug' => $post->post_name,
        'title' => $post->post_title, 'content' => $post->post_content, 'parent' => $post->post_parent,
        'meta' => $meta, 'terms' => $terms];
}
$files = [];
$upload = wp_upload_dir();
if (is_dir($upload['basedir'])) {
    $iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($upload['basedir'], FilesystemIterator::SKIP_DOTS));
    foreach ($iterator as $file) {
        if ($file->isLink()) throw new RuntimeException('Lien symbolique interdit dans les médias.');
        if ($file->isFile()) $files[substr($file->getPathname(), strlen($upload['basedir']) + 1)] = hash_file('sha256', $file->getPathname());
    }
}
ksort($files);
$terms = get_terms(['taxonomy' => ['news_category', 'nav_menu'], 'hide_empty' => false]);
if (is_wp_error($terms)) throw new RuntimeException($terms->get_error_message());
$options = [];
foreach (['studio_starter_project', 'studio_starter_commit', 'studio_starter_fixture', 'page_on_front',
    'show_on_front', 'permalink_structure', 'posts_per_page', 'blogname', 'blog_public',
    'template', 'stylesheet', 'active_plugins', 'theme_mods_starterkit-lonsdale-2027'] as $name) $options[$name] = get_option($name);
// Normalize only the working site's URLs; WordPress GUIDs are intentionally excluded.
$json = wp_json_encode(['entities' => $entities, 'terms' => array_map(static fn($term) => [
    'id' => $term->term_id, 'slug' => $term->slug, 'name' => $term->name, 'taxonomy' => $term->taxonomy], $terms),
    'options' => $options, 'media_files' => $files], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
$json = str_replace(home_url(), '{{SITE_URL}}', $json);
echo wp_json_encode(['version' => 1, 'origin' => home_url(), 'project_id' => get_option('studio_starter_project'),
    'content_revision' => hash('sha256', $json), 'content' => json_decode($json, true, 512, JSON_THROW_ON_ERROR),
    'runtime' => ['wordpress' => get_bloginfo('version'), 'php' => PHP_VERSION, 'acf' => acf_get_setting('version')],
], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
