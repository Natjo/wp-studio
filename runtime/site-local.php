<?php
/** Plugin Name: Studio — copie locale privée */
defined('ABSPATH') || exit;
add_filter('pre_wp_mail', '__return_false', PHP_INT_MAX);
// A private editing copy must not contact licensing, telemetry or translation services.
add_filter('pre_http_request', static function ($pre, $args, $url) {
    $host = wp_parse_url($url, PHP_URL_HOST);
    if (in_array($host, ['127.0.0.1', 'localhost', '::1'], true)) return $pre;
    return new WP_Error('studio_local_only', 'Les services externes sont désactivés dans cette copie locale.');
}, PHP_INT_MAX, 3);
