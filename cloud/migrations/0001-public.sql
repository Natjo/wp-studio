CREATE TABLE IF NOT EXISTS releases (
  release_id TEXT PRIMARY KEY,
  projection_hash TEXT NOT NULL,
  static_release_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public_posts (
  release_id TEXT NOT NULL REFERENCES releases(release_id),
  id INTEGER NOT NULL,
  slug TEXT NOT NULL,
  date_gmt TEXT NOT NULL,
  title_sort TEXT NOT NULL,
  payload TEXT NOT NULL CHECK (json_valid(payload) AND json_extract(payload, '$.status') = 'publish'),
  PRIMARY KEY (release_id, id),
  UNIQUE (release_id, slug)
);
CREATE INDEX IF NOT EXISTS public_posts_date ON public_posts(release_id, date_gmt, id);
CREATE INDEX IF NOT EXISTS public_posts_title ON public_posts(release_id, title_sort, id);
CREATE TABLE IF NOT EXISTS public_terms (
  release_id TEXT NOT NULL REFERENCES releases(release_id),
  id INTEGER NOT NULL,
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  PRIMARY KEY (release_id, id)
);
CREATE TABLE IF NOT EXISTS public_relations (
  release_id TEXT NOT NULL,
  post_id INTEGER NOT NULL,
  term_id INTEGER NOT NULL,
  PRIMARY KEY (release_id, post_id, term_id),
  FOREIGN KEY (release_id, post_id) REFERENCES public_posts(release_id, id),
  FOREIGN KEY (release_id, term_id) REFERENCES public_terms(release_id, id)
);
CREATE INDEX IF NOT EXISTS public_relations_term ON public_relations(release_id, term_id, post_id);
