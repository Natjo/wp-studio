<?php
if (!defined('WP_CLI') || !WP_CLI || wp_get_environment_type() !== 'local') throw new RuntimeException('CLI locale seulement.');
$profile = json_decode(file_get_contents(getenv('STUDIO_NATIVE_STATE') . '/wordpress-profile.json'), true, 512, JSON_THROW_ON_ERROR);
global $wpdb;
$posts = $wpdb->get_results("SELECT * FROM {$wpdb->posts} ORDER BY ID", ARRAY_A);
$entities = [];
foreach ($posts as $row) {
    $meta = get_post_meta((int)$row['ID']);
    unset($meta['_edit_lock'], $meta['_edit_last']);
    foreach ($meta as $name => $values) $meta[$name] = array_map('maybe_unserialize', $values);
    ksort($meta);
    $entities[] = ['id'=>(int)$row['ID'], 'type'=>$row['post_type'], 'status'=>$row['post_status'], 'slug'=>$row['post_name'],
        'title'=>$row['post_title'], 'content'=>$row['post_content'], 'parent'=>(int)$row['post_parent'], 'meta'=>$meta];
}
$tables = [];
foreach (['terms','termmeta','term_taxonomy','term_relationships','icl_translations'] as $suffix) {
    $table = $wpdb->prefix . $suffix;
    if (!$wpdb->get_var($wpdb->prepare('SHOW TABLES LIKE %s', $wpdb->esc_like($table)))) continue;
    $columns = $wpdb->get_col("SHOW COLUMNS FROM `$table`");
    $order = implode(',', array_map(static fn($column) => '`' . str_replace('`', '``', $column) . '`', $columns));
    $tables[$suffix] = $wpdb->get_results("SELECT * FROM `$table` ORDER BY $order", ARRAY_A);
}
$options = [];
$names = $wpdb->get_col("SELECT option_name FROM {$wpdb->options} WHERE option_name LIKE 'options\\_%' OR option_name LIKE '\\_options\\_%' ORDER BY option_name");
$names = array_merge($names, ['blogname','blogdescription','blog_public','show_on_front','page_on_front','page_for_posts','permalink_structure','posts_per_page','template','stylesheet','active_plugins','theme_mods_' . $profile['theme']]);
foreach ($names as $name) {
    if (preg_match('/password|secret|token|api[_-]?key|licen[cs]e/i', $name)) continue;
    $options[$name] = get_option($name);
}
ksort($options);
$files = [];
$base = WP_CONTENT_DIR . '/uploads';
if (is_dir($base)) {
    $iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($base, FilesystemIterator::SKIP_DOTS));
    foreach ($iterator as $file) {
        if ($file->isLink()) throw new RuntimeException('Média lié interdit.');
        if (!$file->isFile()) continue;
        $name = substr($file->getPathname(), strlen($base) + 1);
        if (str_starts_with($name, 'wpml/') || str_contains('/'.$name, '/.')) continue;
        $files[$name] = hash_file('sha256', $file->getPathname());
    }
}
ksort($files);
$json = wp_json_encode(['entities'=>$entities,'tables'=>$tables,'options'=>$options,'media_files'=>$files], JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
$json = str_replace(home_url(), '{{SITE_URL}}', $json);
echo wp_json_encode(['version'=>2,'origin'=>home_url(),'project_id'=>$profile['project_id'],'content_revision'=>hash('sha256',$json),
    'content'=>json_decode($json,true,512,JSON_THROW_ON_ERROR), 'runtime'=>['wordpress'=>get_bloginfo('version'),'php'=>PHP_VERSION,'acf'=>function_exists('acf_get_setting') ? acf_get_setting('version') : null]],JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
