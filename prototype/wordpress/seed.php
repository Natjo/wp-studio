<?php
// Invoked exclusively by WP-CLI against the dedicated local fixture.
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local') {
    throw new RuntimeException('Fixture réservée au CLI local.');
}
if (get_option('studio_fixture_version')) {
    if (get_option('studio_fixture_version') !== '1') WP_CLI::error('Version de fixture incompatible.');
    WP_CLI::success('Fixture déjà initialisée : aucun contenu remplacé.');
    return;
}
if (!function_exists('update_field')) WP_CLI::error('ACF doit être actif.');
// Refuse a partial/foreign installation rather than deleting or merging content.
if (get_posts(['post_type' => ['page', 'news'], 'post_status' => 'any', 'numberposts' => 1])) {
    WP_CLI::error('Site non vide : initialisation refusée.');
}
function studio_fixture_post(array $args, int $number): int {
    $id = wp_insert_post($args, true);
    if (is_wp_error($id)) throw new RuntimeException($id->get_error_message());
    update_post_meta($id, '_studio_uuid', sprintf('57a71000-0000-4000-8000-%012d', $number));
    return $id;
}
$home = studio_fixture_post(['post_type' => 'page', 'post_status' => 'publish',
    'post_title' => 'Bienvenue dans Studio', 'post_name' => 'accueil',
    'post_content' => '<p>Un site de démonstration indépendant pour tester WordPress, ACF et la publication statique.</p>'], 1);
studio_fixture_post(['post_type' => 'page', 'post_status' => 'publish',
    'post_title' => 'À propos du prototype', 'post_name' => 'a-propos',
    'post_content' => '<p>Tous les contenus sont fictifs. Aucun service Cloudflare n’est encore connecté.</p>'], 2);
update_option('show_on_front', 'page');
update_option('page_on_front', $home);
update_option('blog_public', '0');
update_option('permalink_structure', '/%postname%/');
update_option('timezone_string', 'Europe/Paris');

// Generate a real PNG locally; no external media request or licensing dependency.
$chunk = static function (string $type, string $data): string {
    return pack('N', strlen($data)) . $type . $data . pack('N', crc32($type . $data));
};
$pixels = str_repeat("\x00" . str_repeat("\x73\x62\xb7", 640), 360);
$png = "\x89PNG\r\n\x1a\n" . $chunk('IHDR', pack('NNCCCCC', 640, 360, 8, 2, 0, 0, 0))
    . $chunk('IDAT', gzcompress($pixels)) . $chunk('IEND', '');
$upload = wp_upload_bits('studio-demo.png', null, $png);
if ($upload['error']) throw new RuntimeException($upload['error']);
$image = wp_insert_attachment(['post_title' => 'Illustration fictive Studio', 'post_mime_type' => 'image/png',
    'post_status' => 'inherit'], $upload['file'], 0, true);
if (is_wp_error($image)) throw new RuntimeException($image->get_error_message());
require_once ABSPATH . 'wp-admin/includes/image.php';
wp_update_attachment_metadata($image, wp_generate_attachment_metadata($image, $upload['file']));
update_post_meta($image, '_wp_attachment_image_alt', 'Aplat violet de démonstration');
update_post_meta($image, '_studio_uuid', '57a71000-0000-4000-8000-000000000003');
$terms = [];
foreach (['atelier' => 'Atelier', 'agence' => 'Agence'] as $slug => $name) {
    $term = wp_insert_term($name, 'news_topic', ['slug' => $slug]);
    if (is_wp_error($term)) throw new RuntimeException($term->get_error_message());
    $terms[] = $term['term_id'];
}
$news = [];
for ($i = 1; $i <= 7; $i++) {
    $status = $i === 6 ? 'draft' : ($i === 7 ? 'private' : 'publish');
    $title = $i === 6 ? 'STUDIO_DRAFT_SENTINEL' : ($i === 7 ? 'STUDIO_PRIVATE_SENTINEL' : "Actualité de démonstration $i");
    $id = studio_fixture_post(['post_type' => 'news', 'post_status' => $status,
        'post_title' => $title, 'post_name' => "nouvelle-$i",
        'post_date' => sprintf('2026-01-%02d 12:00:00', $i),
        'post_content' => '<p>Un contenu fictif pour vérifier le rendu PHP et les données publiques.</p>'], 10 + $i);
    $news[] = $id;
    wp_set_object_terms($id, [(int) $terms[$i % 2]], 'news_topic');
    update_field('field_studio_subtitle', "Sous-titre ACF $i", $id);
    update_field('field_studio_image', $image, $id);
    set_post_thumbnail($id, $image);
}
foreach ($news as $offset => $id) {
    $linked = $news[($offset + 1) % 5]; // Public relations never target private fixtures.
    update_field('field_studio_related', [$linked], $id);
    update_field('field_studio_panel', ['label' => 'À découvrir', 'linked_news' => $linked], $id);
}
flush_rewrite_rules();
update_option('studio_fixture_version', '1');
WP_CLI::success('Fixture créée : deux pages, cinq actualités publiques, deux contenus non publics et un média.');
