<?php
// WP-CLI eval-file --skip-wordpress: the password never enters argv or a prompt.
if (!defined('WP_CLI') || !WP_CLI) throw new RuntimeException('CLI seulement.');
define('WP_INSTALLING', true);
require '/var/www/html/wp-load.php';
require_once ABSPATH . 'wp-admin/includes/upgrade.php';
if (is_blog_installed()) throw new RuntimeException('Le site est déjà installé.');
$password = file_get_contents('/run/secrets/admin_password');
if (!is_string($password) || strlen($password) < 24) throw new RuntimeException('Secret local manquant.');
$result = wp_install('Starter Studio Démonstration', 'studio', 'studio@example.invalid', false, '', $password);
if (is_wp_error($result)) throw new RuntimeException('Installation WordPress impossible.');
WP_CLI::success('WordPress installé avec un compte local neuf.');
