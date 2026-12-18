<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local') throw new RuntimeException('CLI local seulement.');
if (!get_role('administrator')) throw new RuntimeException('Définition des rôles WordPress absente.');
if (get_users(['number' => 1])) throw new RuntimeException('Comptes existants : création refusée.');
$password = file_get_contents('/run/secrets/admin_password');
if (!is_string($password) || strlen($password) < 24) throw new RuntimeException('Secret local manquant.');
$id = wp_insert_user(['user_login' => 'studio', 'user_email' => 'studio@example.invalid',
    'display_name' => 'Studio', 'user_pass' => $password, 'role' => 'administrator']);
if (is_wp_error($id)) throw new RuntimeException('Création du compte local impossible.');
// Match a fresh WordPress install: the newly assigned address needs no immediate reminder.
update_option('admin_email_lifespan', time() + 6 * MONTH_IN_SECONDS);
WP_CLI::success('Compte administrateur local créé.');
