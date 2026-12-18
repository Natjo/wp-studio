<?php defined('ABSPATH') || exit; ?>
<!doctype html>
<html lang="fr">
<head>
    <meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <?php wp_head(); ?>
    <link rel="stylesheet" href="<?php echo esc_url(get_stylesheet_uri()); ?>">
</head>
<body>
<header><p>WP Static Studio · Démonstration</p><nav aria-label="Navigation principale">
    <a href="<?php echo esc_url(home_url('/')); ?>">Accueil</a>
    <a href="<?php echo esc_url(get_post_type_archive_link('news')); ?>">Actualités</a>
    <a href="<?php echo esc_url(home_url('/a-propos/')); ?>">À propos</a>
</nav></header>
<main id="main">
<?php if (is_404()): ?>
    <h1>Page introuvable</h1><p>Cette adresse n’existe pas.</p>
<?php elseif (is_post_type_archive('news') || is_tax('news_topic')): ?>
    <h1><?php echo esc_html(is_tax() ? single_term_title('', false) : 'Actualités'); ?></h1>
    <div class="news-list" id="news-list">
    <?php while (have_posts()): the_post(); studio_fixture_card(get_the_ID()); endwhile; ?>
    </div>
    <nav class="pagination" aria-label="Pagination"><?php echo paginate_links(['prev_text' => 'Précédent', 'next_text' => 'Suivant']); ?></nav>
    <button type="button" data-load-next hidden>Charger la page suivante</button>
<?php else: ?>
    <?php while (have_posts()): the_post(); ?>
        <h1><?php the_title(); ?></h1>
        <?php if (get_post_type() === 'news'): ?>
            <p><?php echo esc_html((string) get_field('subtitle')); ?></p>
            <?php echo wp_get_attachment_image((int) get_field('image', false, false), 'large'); ?>
        <?php endif; ?>
        <?php the_content(); ?>
        <?php if (is_front_page()): ?>
            <h2>Les dernières actualités</h2><div class="news-list">
            <?php
            $news = new WP_Query(['post_type' => 'news', 'post_status' => 'publish', 'posts_per_page' => 2]);
            foreach ($news->posts as $item) studio_fixture_card($item->ID);
            ?>
            </div>
        <?php endif; ?>
    <?php endwhile; ?>
<?php endif; ?>
</main>
<footer>Données fictives · Prototype local · Aucun formulaire d’envoi</footer>
<?php wp_footer(); ?>
<script src="<?php echo esc_url(get_template_directory_uri() . '/pagination.js'); ?>" defer></script>
</body>
</html>
