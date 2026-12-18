<?php
if (!defined('WP_CLI') || !WP_CLI) throw new RuntimeException('CLI seulement.');
$fail = static function (bool $ok, string $message): void {
    if (!$ok) WP_CLI::error($message);
};
$fail(get_option('studio_fixture_version') === '1', 'Version de fixture absente.');
$fail(function_exists('get_field'), 'ACF absent.');
$posts = get_posts(['post_type' => ['page', 'news', 'attachment'], 'post_status' => ['publish', 'draft', 'private', 'inherit'], 'numberposts' => -1]);
$uuids = [];
foreach ($posts as $post) {
    $uuid = get_post_meta($post->ID, '_studio_uuid', true);
    $fail((bool) preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/', $uuid), 'UUID absent ou invalide.');
    $fail(!in_array($uuid, $uuids, true), 'UUID dupliqué.');
    $uuids[] = $uuid;
    if ($post->post_type !== 'news') continue;
    $image = (int) get_field('image', $post->ID, false);
    $fail(get_post_type($image) === 'attachment' && is_file(get_attached_file($image)), 'Média ACF non résolu.');
    $related = get_field('related', $post->ID, false);
    $fail(count($related) === 1 && get_post_status((int) $related[0]) === 'publish', 'Relation ACF non résolue.');
    $raw_panel = get_field('panel', $post->ID, false);
    $panel = get_field('panel', $post->ID);
    $fail($raw_panel['field_studio_panel_label'] === 'À découvrir'
        && (int) $raw_panel['field_studio_panel_link'] === (int) $related[0]
        && $panel['label'] === 'À découvrir'
        && (int) $panel['linked_news'] === (int) $related[0], 'Relation imbriquée non résolue.');
}
$counts = wp_count_posts('news');
$fail((int) $counts->publish === 5 && (int) $counts->draft === 1 && (int) $counts->private === 1, 'Statuts inattendus.');
$fail(count($uuids) === 10, 'Nombre d’entités inattendu.');
WP_CLI::success('UUID, statuts, médias, relations ACF et relations imbriquées vérifiés.');
