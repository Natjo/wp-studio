<?php
/** Plugin Name: Studio — environnement local de test */
defined('ABSPATH') || exit;
// Test sites never send email; this file is part of the authenticated package.
add_filter('pre_wp_mail', '__return_false', PHP_INT_MAX);
