-- Coverage checks from the plan. Run after every crawl:
--   psql -d hookset -f sql/90_coverage.sql

\echo '--- row counts'
SELECT 'pattern' AS tbl, count(*) FROM pattern
UNION ALL SELECT 'variant', count(*) FROM variant
UNION ALL SELECT 'variant_color', count(*) FROM variant_color
UNION ALL SELECT 'variant_size', count(*) FROM variant_size
UNION ALL SELECT 'variant_hook', count(*) FROM variant_hook
UNION ALL SELECT 'recipe_line', count(*) FROM recipe_line
UNION ALL SELECT 'material', count(*) FROM material
UNION ALL SELECT 'pattern_alias', count(*) FROM pattern_alias
UNION ALL SELECT 'pattern_imitation', count(*) FROM pattern_imitation
UNION ALL SELECT 'pattern_target_fish', count(*) FROM pattern_target_fish
UNION ALL SELECT 'pattern_fly_type (second types)', count(*) FROM pattern_fly_type
UNION ALL SELECT 'pattern_style_tag', count(*) FROM pattern_style_tag;

\echo '--- patterns by source and type'
SELECT s.name AS source, ft.name AS fly_type, count(*) AS patterns
FROM pattern p JOIN source s ON s.id = p.source_id JOIN fly_type ft ON ft.id = p.fly_type_id
GROUP BY 1, 2 ORDER BY 1, 2;

\echo '--- gaps (how many rows are missing each thing)'
SELECT 'patterns with no variant'          AS gap, count(*) FROM pattern p WHERE NOT EXISTS (SELECT 1 FROM variant v WHERE v.pattern_id = p.id)
UNION ALL SELECT 'patterns with no imitation tag',  count(*) FROM pattern p WHERE NOT EXISTS (SELECT 1 FROM pattern_imitation i WHERE i.pattern_id = p.id)
UNION ALL SELECT 'patterns with no target fish',   count(*) FROM pattern p WHERE NOT EXISTS (SELECT 1 FROM pattern_target_fish f WHERE f.pattern_id = p.id)
UNION ALL SELECT 'patterns with no typical size range', count(*) FROM pattern WHERE typical_size_small_id IS NULL
UNION ALL SELECT 'variants with no recipe',         count(*) FROM variant v WHERE NOT EXISTS (SELECT 1 FROM recipe_line r WHERE r.variant_id = v.id)
UNION ALL SELECT 'variants with no color',          count(*) FROM variant v WHERE NOT EXISTS (SELECT 1 FROM variant_color c WHERE c.variant_id = v.id)
UNION ALL SELECT 'variants with no size',           count(*) FROM variant v WHERE NOT EXISTS (SELECT 1 FROM variant_size z WHERE z.variant_id = v.id)
UNION ALL SELECT 'variants with no hook',           count(*) FROM variant v WHERE NOT EXISTS (SELECT 1 FROM variant_hook h WHERE h.variant_id = v.id)
UNION ALL SELECT 'patterns with no original variant', count(*) FROM pattern p WHERE NOT EXISTS (SELECT 1 FROM variant v WHERE v.pattern_id = p.id AND v.is_original);

\echo '--- possible base patterns (Parachute Adams -> Adams); review before setting base_pattern_id'
SELECT child.name AS pattern, parent.name AS looks_based_on
FROM pattern child JOIN pattern parent
  ON child.id <> parent.id AND lower(child.name) LIKE '% ' || lower(parent.name)
WHERE child.base_pattern_id IS NULL
ORDER BY 1;
