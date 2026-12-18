<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_starter_fixture') !== '1' || !function_exists('wp_static_collect_urls')) {
    throw new RuntimeException('Inventaire réservé au starter local.');
}
$urls = wp_static_collect_urls();
$search = [];
foreach (get_posts(['post_type' => ['page', 'news'], 'post_status' => 'publish',
    'has_password' => false, 'numberposts' => -1, 'orderby' => 'ID', 'order' => 'ASC']) as $post) {
    $search[] = ['url' => get_permalink($post), 'title' => get_the_title($post)];
    if (get_post_meta($post->ID, '_wp_page_template', true) !== 'template-hub.php') continue;
    $type = get_post_meta($post->ID, 'hub_post_type', true);
    if (!$type || !post_type_exists($type)) throw new RuntimeException('Type du hub absent.');
    $query = new WP_Query(['post_type' => $type, 'post_status' => 'publish',
        'has_password' => false, 'posts_per_page' => (int) get_option('posts_per_page'), 'fields' => 'ids']);
    for ($page = 2; $page <= $query->max_num_pages; $page++) {
        $urls[] = trailingslashit(get_permalink($post)) . 'page/' . $page . '/';
    }
}
echo wp_json_encode(['urls' => array_values(array_unique($urls)), 'search' => $search], JSON_UNESCAPED_SLASHES);
