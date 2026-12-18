"""Read-only editorial identity, excluding live sessions, cron and plugin caches."""
import re
from static_build import require


def query(prefix):
    require(re.fullmatch(r'[A-Za-z0-9_]{1,32}',prefix),'Préfixe source invalide.')
    specs=[('posts','ID',['ID','post_author','post_date','post_date_gmt','post_content','post_title','post_excerpt','post_status','post_name','post_modified','post_modified_gmt','post_parent','guid','menu_order','post_type','post_mime_type'],'1=1'),
           ('postmeta','meta_id',['meta_id','post_id','meta_key','meta_value'],"meta_key NOT IN ('_edit_lock','_edit_last')"),
           ('terms','term_id',['term_id','name','slug','term_group'],'1=1'),
           ('term_taxonomy','term_taxonomy_id',['term_taxonomy_id','term_id','taxonomy','description','parent','count'],'1=1'),
           ('term_relationships','object_id,term_taxonomy_id',['object_id','term_taxonomy_id','term_order'],'1=1'),
           ('options','option_name',['option_name','option_value'],"option_name REGEXP '^_?options_' OR option_name IN ('home','siteurl','blogname','blogdescription','stylesheet','template','active_plugins','page_on_front','page_for_posts','show_on_front','permalink_structure','posts_per_page')"),
           ('users','ID',['ID','user_login','user_pass','user_email','display_name'],'1=1')]
    parts=[]
    for suffix,order,columns,where in specs:
        fields=','.join('`'+name+'`' for name in columns)
        parts.append(f"(SELECT COALESCE(GROUP_CONCAT(SHA2(JSON_ARRAY({fields}),256) ORDER BY {order} SEPARATOR ''),'') FROM `{prefix}{suffix}` WHERE {where})")
    return 'SET SESSION group_concat_max_len=16777216; SELECT SHA2(CONCAT('+','.join(parts)+'),256);'
