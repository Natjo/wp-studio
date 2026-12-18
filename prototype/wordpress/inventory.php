<?php
// Private WP-CLI inventory; never installed as an HTTP endpoint.
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_fixture_version') !== '1' || get_stylesheet() !== 'studio-fixture') {
    throw new RuntimeException('Inventaire réservé à la fixture locale Studio.');
}
$posts = get_posts(['post_type' => ['page', 'news'], 'post_status' => 'publish',
    'numberposts' => -1, 'orderby' => 'ID', 'order' => 'ASC']);
$routes = [];
$route = static function (string $url) use (&$routes): void {
    if (strpos($url, home_url('/')) !== 0) throw new RuntimeException('Route hors origine locale.');
    $path = wp_parse_url($url, PHP_URL_PATH);
    $routes[$path] = ['path' => $path, 'status' => 200];
};
foreach ($posts as $post) {
    if ($post->post_password !== '') throw new RuntimeException('Contenu protégé : export non pris en charge.');
    $route(get_permalink($post));
}
$public_news = array_filter($posts, static fn($post) => $post->post_type === 'news');
$archive = get_post_type_archive_link('news');
for ($page = 1; $page <= max(1, (int) ceil(count($public_news) / 2)); $page++) {
    $route($archive . ($page > 1 ? "page/$page/" : ''));
}
$terms = get_terms(['taxonomy' => 'news_topic', 'hide_empty' => true]);
if (is_wp_error($terms)) throw new RuntimeException($terms->get_error_message());
foreach ($terms as $term) {
    $url = get_term_link($term);
    if (is_wp_error($url)) throw new RuntimeException($url->get_error_message());
    for ($page = 1; $page <= max(1, (int) ceil($term->count / 2)); $page++) {
        $route($url . ($page > 1 ? "page/$page/" : ''));
    }
}
ksort($routes);
// Detect concurrent editorial changes. Only the digest leaves this process.
global $wpdb;
$tables = [];
foreach (['posts', 'postmeta', 'terms', 'term_taxonomy', 'term_relationships'] as $name) {
    $table = $wpdb->$name;
    $tables[$name] = $wpdb->get_results("SELECT * FROM `$table` ORDER BY 1, 2", ARRAY_A);
    if ($wpdb->last_error) throw new RuntimeException('Lecture de révision impossible.');
}
$options = [];
foreach (['blogname', 'blogdescription', 'blog_public', 'page_on_front', 'show_on_front', 'permalink_structure'] as $name) {
    $options[$name] = get_option($name);
}
echo wp_json_encode([
    'version' => 1, 'origin' => home_url(), 'routes' => array_values($routes),
    'source_revision' => hash('sha256', wp_json_encode([$tables, $options])),
    'noindex' => get_option('blog_public') !== '1',
], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
