<?php
// Explicit public projection of the fixture. No users/options/dumps/metadata export.
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_fixture_version') !== '1' || get_stylesheet() !== 'studio-fixture') {
    throw new RuntimeException('Projection réservée à la fixture Studio locale.');
}
$published = get_posts(['post_type' => 'news', 'post_status' => 'publish',
    'numberposts' => -1, 'orderby' => 'ID', 'order' => 'ASC']);
if (count($published) > 100) throw new RuntimeException('Projection limitée à 100 actualités pour le prototype.');
foreach ($published as $post) {
    if ($post->post_password !== '') throw new RuntimeException('Actualité protégée non exportable.');
}
$allowed_ids = array_map('intval', wp_list_pluck($published, 'ID'));
$fields = ['id', 'date', 'date_gmt', 'modified', 'modified_gmt', 'slug', 'status', 'type',
    'link', 'title', 'content', 'excerpt', 'news_topic'];
$request = new WP_REST_Request('GET', '/wp/v2/news');
$request->set_query_params(['per_page' => 100, 'orderby' => 'id', 'order' => 'asc']);
$response = rest_do_request($request);
if ($response->get_status() !== 200) throw new RuntimeException('Lecture REST locale impossible.');
$rows = [];
foreach ($response->get_data() as $item) {
    if ($item['status'] !== 'publish' || !in_array($item['id'], $allowed_ids, true)) {
        throw new RuntimeException('Statut inattendu dans la projection.');
    }
    $id = (int) $item['id'];
    $acf = get_fields($id);
    $related = array_map('intval', $acf['related'] ?? []);
    $linked = (int) ($acf['panel']['linked_news'] ?? 0);
    if (array_diff($related, $allowed_ids) || ($linked && !in_array($linked, $allowed_ids, true))) {
        throw new RuntimeException('Une relation ACF vise un contenu non public.');
    }
    $image = (int) ($acf['image'] ?? 0);
    if (get_post_type($image) !== 'attachment' || !is_file(get_attached_file($image))) {
        throw new RuntimeException('Image ACF non résolue.');
    }
    $row = array_intersect_key($item, array_fill_keys($fields, true));
    $row['acf'] = [
        'subtitle' => (string) ($acf['subtitle'] ?? ''), 'image' => $image, 'related' => $related,
        'panel' => ['label' => (string) ($acf['panel']['label'] ?? ''), 'linked_news' => $linked ?: null],
    ];
    $rows[] = $row;
}
$terms = get_terms(['taxonomy' => 'news_topic', 'hide_empty' => true]);
if (is_wp_error($terms)) throw new RuntimeException($terms->get_error_message());
echo wp_json_encode([
    'version' => 1, 'posts' => $rows,
    'terms' => array_map(static fn($term) => ['id' => (int) $term->term_id, 'slug' => $term->slug,
        'name' => $term->name, 'count' => (int) $term->count], $terms),
], JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR);
