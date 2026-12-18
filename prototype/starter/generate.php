<?php
// Docker adapter for the pinned wp-static plugin; never changes the source theme.
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local'
    || get_option('studio_starter_fixture') !== '1' || !function_exists('wp_static_do_full_generation')) {
    throw new RuntimeException('Génération réservée au starter local de test.');
}
add_filter('wp_static_internal_host', static function () { return ['wordpress']; });
add_filter('http_request_args', static function ($args, $url) {
    if (wp_parse_url($url, PHP_URL_HOST) === 'wordpress') {
        $origin = wp_parse_url(home_url());
        $args['headers']['Host'] = $origin['host'] . (isset($origin['port']) ? ':' . $origin['port'] : '');
    }
    return $args;
}, 10, 2);
$result = wp_static_do_full_generation();
echo wp_json_encode($result, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT) . "\n";
if (!empty($result['failed'])) WP_CLI::halt(1);
