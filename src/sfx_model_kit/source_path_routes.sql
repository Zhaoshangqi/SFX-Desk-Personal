SELECT a.path, p.original_root, p.replacement_root
FROM main.audio_files AS a
LEFT JOIN main.path_aliases AS p ON p.library_id = a.library_id
WHERE a.id = ?1
ORDER BY p.original_root COLLATE BINARY
