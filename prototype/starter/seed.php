<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_stylesheet() !== 'starterkit-lonsdale-2027') throw new RuntimeException('Fixture locale uniquement.');
if (get_option('studio_starter_fixture') === '1') {
    WP_CLI::success('Starter déjà initialisé : aucun contenu remplacé.');
    return;
}
if (get_posts(['post_type' => ['page', 'news'], 'post_status' => 'any', 'numberposts' => 1])) {
    WP_CLI::error('Base non vide sans marqueur : initialisation refusée.');
}
if (!function_exists('acf_get_field') || !acf_get_field('field_669e66a6b1d81')) WP_CLI::error('Champs ACF Pro non chargés.');
function studio_starter_post(array $args, int $number): int {
    $id = wp_insert_post($args, true);
    if (is_wp_error($id)) throw new RuntimeException($id->get_error_message());
    update_post_meta($id, '_studio_uuid', sprintf('73a71000-0000-4000-8000-%012d', $number));
    return $id;
}
$chunk = static function (string $type, string $data): string {
    return pack('N', strlen($data)) . $type . $data . pack('N', crc32($type . $data));
};
$png = "\x89PNG\r\n\x1a\n" . $chunk('IHDR', pack('NNCCCCC', 640, 360, 8, 2, 0, 0, 0))
    . $chunk('IDAT', gzcompress(str_repeat("\x00" . str_repeat("\x73\x62\xb7", 640), 360))) . $chunk('IEND', '');
$upload = wp_upload_bits('starter-studio-demo.png', null, $png);
if ($upload['error']) throw new RuntimeException($upload['error']);
$image = wp_insert_attachment(['post_title' => 'Image de démonstration Studio', 'post_mime_type' => 'image/png',
    'post_status' => 'inherit'], $upload['file'], 0, true);
if (is_wp_error($image)) throw new RuntimeException($image->get_error_message());
require_once ABSPATH . 'wp-admin/includes/image.php';
wp_update_attachment_metadata($image, wp_generate_attachment_metadata($image, $upload['file']));
update_post_meta($image, '_studio_uuid', '73a71000-0000-4000-8000-000000000003');
update_post_meta($image, '_wp_attachment_image_alt', 'Image violette de démonstration');
$home = studio_starter_post(['post_type' => 'page', 'post_status' => 'publish',
    'post_title' => 'Starter Studio', 'post_name' => 'accueil'], 1);
$about = studio_starter_post(['post_type' => 'page', 'post_status' => 'publish',
    'post_title' => 'À propos de Studio', 'post_name' => 'a-propos'], 2);
$hub = studio_starter_post(['post_type' => 'page', 'post_status' => 'publish',
    'post_title' => 'Actualités du starter', 'post_name' => 'actualites'], 4);
update_post_meta($hub, '_wp_page_template', 'template-hub.php');
update_post_meta($hub, 'hub_post_type', 'news');
update_option('show_on_front', 'page');
update_option('page_on_front', $home);
update_option('blog_public', '0');
update_option('permalink_structure', '/%postname%/');
update_option('posts_per_page', 2);
update_option('timezone_string', 'Europe/Paris');
update_field('field_6a394c7bf6046', [
    'suptitle' => '<p>Prototype WP Static Studio</p>', 'title' => 'Le starter dans Studio',
    'text' => '<p>Un véritable thème PHP et ACF Pro, installé dans un environnement isolé.</p>',
    'link' => ['url' => home_url('/a-propos/'), 'title' => 'Découvrir le prototype', 'target' => ''],
    'images' => ['desktop' => $image, 'mobile' => $image],
], $home);
update_field('field_6a5defb7d269c', ['title' => 'À propos de Studio', 'text' => '<p>Contenus fictifs pour vérifier le transport du site.</p>'], $about);
update_field('field_669e66a6b1d81', [
    ['acf_fc_layout' => 'text', 'title' => 'Un site transportable', 'text' => '<p>Ce contenu doit rester éditable après import.</p>'],
], $about);
$terms = [];
foreach (['atelier' => 'Atelier', 'agence' => 'Agence'] as $slug => $name) {
    $term = wp_insert_term($name, 'news_category', ['slug' => $slug]);
    if (is_wp_error($term)) throw new RuntimeException($term->get_error_message());
    $terms[] = (int) $term['term_id'];
}
$news = [];
for ($i = 1; $i <= 7; $i++) {
    $status = $i === 6 ? 'draft' : ($i === 7 ? 'private' : 'publish');
    $title = $i === 6 ? 'STUDIO_STARTER_DRAFT_SENTINEL' : ($i === 7 ? 'STUDIO_STARTER_PRIVATE_SENTINEL' : "Actualité Studio $i");
    $id = studio_starter_post(['post_type' => 'news', 'post_status' => $status, 'post_name' => "nouvelle-$i",
        'post_title' => $title, 'post_date' => sprintf('2026-01-%02d 12:00:00', $i)], 10 + $i);
    $news[] = $id;
    wp_set_object_terms($id, [$terms[$i % 2]], 'news_category');
    update_field('field_card_news_group', ['text' => "Résumé de l’actualité $i", 'images' => ['desktop' => $image, 'mobile' => $image]], $id);
    update_field('field_6a66100a319fd', ['title' => $title, 'date' => sprintf('202601%02d', $i),
        'images' => ['desktop' => $image, 'mobile' => $image]], $id);
    update_field('field_669e66a6b1d81', [['acf_fc_layout' => 'text', 'title' => 'Contenu ACF', 'text' => '<p>Le contenu de cette actualité est stocké dans un flexible content.</p>']], $id);
}
update_field('field_669e66a6b1d81', [
    ['acf_fc_layout' => 'text-image', 'title' => '<h2>Un véritable starter</h2>',
        'text' => '<p>Vérifier <a href="' . esc_url(home_url('/a-propos/')) . '">les liens et images</a> après import.</p>', 'image' => $image],
    ['acf_fc_layout' => 'accordion', 'title' => 'Questions fréquentes', 'items' => [
        ['title' => 'Le contenu reste-t-il éditable ?', 'text' => '<p>Oui, dans WordPress local.</p>'],
        ['title' => 'La base source est-elle remplacée ?', 'text' => '<p>Non, le transport utilise une copie.</p>'],
    ]],
    ['acf_fc_layout' => 'pushes', 'title' => '<h2>Les dernières actualités</h2>', 'items' => [$news[0], $news[1]]],
], $home);
$menu = wp_create_nav_menu('Navigation Studio');
if (is_wp_error($menu)) throw new RuntimeException($menu->get_error_message());
foreach ([$home, $about, $hub] as $index => $id) {
    $item = wp_update_nav_menu_item($menu, 0, ['menu-item-object-id' => $id, 'menu-item-object' => 'page',
        'menu-item-type' => 'post_type', 'menu-item-status' => 'publish']);
    if (is_wp_error($item)) throw new RuntimeException($item->get_error_message());
    update_post_meta($item, '_studio_uuid', sprintf('73a71000-0000-4000-8000-%012d', 30 + $index));
}
$mods = get_theme_mod('nav_menu_locations', []);
$mods['menu-header'] = $menu;
$mods['menu-footer'] = $menu;
set_theme_mod('nav_menu_locations', $mods);
update_option('studio_starter_project', wp_generate_uuid4());
update_option('studio_starter_commit', '8710d3561acef116ef8236d343e9607e8dc266dc');
update_option('studio_starter_fixture', '1');
flush_rewrite_rules();
WP_CLI::success('Starter initialisé : trois pages, cinq actualités publiques, deux contenus privés, ACF Pro, média et menus.');
