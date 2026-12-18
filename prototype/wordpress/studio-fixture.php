<?php
/**
 * Plugin Name: Studio — fixture locale
 * Description: Données et champs du prototype, sans service distant.
 * Version: 0.1.0
 */
defined('ABSPATH') || exit;

add_action('init', static function (): void {
    register_post_type('news', [
        'label' => 'Actualités', 'public' => true, 'show_in_rest' => true,
        'has_archive' => true, 'rewrite' => ['slug' => 'actualites'],
        'supports' => ['title', 'editor', 'excerpt', 'thumbnail', 'custom-fields'],
    ]);
    register_taxonomy('news_topic', ['news'], [
        'label' => 'Thématiques', 'public' => true, 'show_in_rest' => true,
        'rewrite' => ['slug' => 'thematique'],
    ]);
});

add_action('acf/init', static function (): void {
    acf_add_local_field_group([
        'key' => 'group_studio_news', 'title' => 'Démonstration Studio',
        'show_in_rest' => 1,
        'fields' => [
            ['key' => 'field_studio_subtitle', 'name' => 'subtitle', 'label' => 'Sous-titre', 'type' => 'text'],
            ['key' => 'field_studio_image', 'name' => 'image', 'label' => 'Image', 'type' => 'image', 'return_format' => 'id'],
            ['key' => 'field_studio_related', 'name' => 'related', 'label' => 'Actualités liées',
                'type' => 'relationship', 'post_type' => ['news'], 'return_format' => 'id'],
            ['key' => 'field_studio_panel', 'name' => 'panel', 'label' => 'Encadré', 'type' => 'group',
                'sub_fields' => [
                    ['key' => 'field_studio_panel_label', 'name' => 'label', 'label' => 'Libellé', 'type' => 'text'],
                    ['key' => 'field_studio_panel_link', 'name' => 'linked_news', 'label' => 'Actualité',
                        'type' => 'post_object', 'post_type' => ['news'], 'return_format' => 'id'],
                ]],
        ],
        'location' => [[['param' => 'post_type', 'operator' => '==', 'value' => 'news']]],
    ]);
});

add_action('after_setup_theme', static function (): void {
    add_theme_support('title-tag');
    add_theme_support('post-thumbnails');
});

// Rendering profile for the fixture exporter only. Normal preview is unchanged.
add_action('template_redirect', static function (): void {
    if (($_SERVER['HTTP_X_STUDIO_STATIC'] ?? '') !== 'fixture-v1') return;
    remove_action('wp_head', 'print_emoji_detection_script', 7);
    remove_action('wp_enqueue_scripts', 'wp_enqueue_emoji_styles', 10);
    remove_action('wp_print_styles', 'print_emoji_styles', 10);
    remove_action('wp_footer', 'wp_print_speculation_rules', 10);
    remove_action('wp_head', 'feed_links', 2);
    remove_action('wp_head', 'feed_links_extra', 3);
    remove_action('wp_head', 'rest_output_link_wp_head', 10);
    remove_action('wp_head', 'wp_oembed_add_discovery_links', 10);
    remove_action('wp_head', 'rsd_link', 10);
    remove_action('wp_head', 'wp_shortlink_wp_head', 10);
    remove_action('wp_head', 'rel_canonical', 10);
    remove_action('wp_head', 'wp_generator', 10);
});

add_action('pre_get_posts', static function (WP_Query $query): void {
    if (!is_admin() && $query->is_main_query() && ($query->is_post_type_archive('news') || $query->is_tax('news_topic'))) {
        $query->set('posts_per_page', 2);
    }
});

function studio_fixture_card(int $id): void {
    ?>
    <article class="card" data-news-id="<?php echo esc_attr((string) $id); ?>">
        <?php $image = (int) get_field('image', $id, false); ?>
        <?php if ($image) echo wp_get_attachment_image($image, 'medium'); ?>
        <h2><a href="<?php echo esc_url(get_permalink($id)); ?>"><?php echo esc_html(get_the_title($id)); ?></a></h2>
        <p><?php echo esc_html((string) get_field('subtitle', $id)); ?></p>
    </article>
    <?php
}
