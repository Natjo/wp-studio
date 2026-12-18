<?php
// Loopback-only WordPress front controller; private files never leave the host.
$root = realpath($_SERVER['DOCUMENT_ROOT']);
$path = rawurldecode(parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) ?? '/');
if (!$root || str_contains($path, "\0") || str_contains($path, '\\')
    || preg_match('~^/wp-content/uploads/.*\.(?:php[0-9]*|phtml|phar)(?:/|$)~i', $path)
    || preg_match('~(?:^|/)(?:\.[^/]*|wp-config\.php|wp-cli\.yml|.*\.(?:sql|env|log|bak|ini|pem|key))(?:/|$)~i', $path)) {
    http_response_code(404); exit;
}
$file = realpath($root . $path);
if ($file && $file !== $root && !str_starts_with($file, $root . DIRECTORY_SEPARATOR)) { http_response_code(404); exit; }
if ($file && is_file($file)) {
    if (strtolower(pathinfo($file, PATHINFO_EXTENSION)) === 'php') {
        if (str_starts_with($path, '/wp-content/uploads/')) { http_response_code(404); exit; }
        require $file; return;
    }
    return false;
}
if ($file && is_dir($file) && is_file($file . '/index.php')) {
    if (!str_ends_with($path, '/')) { header('Location: ' . $path . '/', true, 301); exit; }
    require $file . '/index.php'; return;
}
$_SERVER['SCRIPT_NAME'] = '/index.php';
require $root . '/index.php';
