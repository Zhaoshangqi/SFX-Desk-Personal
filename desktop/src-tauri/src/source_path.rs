use std::{
    collections::HashSet,
    path::{Component, Path, PathBuf},
};

use crate::{db::open_catalog_reader, error::PublicError};

const ROUTES: &str = include_str!("../../../src/sfx_model_kit/source_path_routes.sql");
type Route = (String, Option<String>, Option<String>);

pub(crate) fn resolve_batch(
    database: &Path,
    file_ids: &[i64],
) -> Result<Vec<PathBuf>, PublicError> {
    // Materialize routes before probing disks so offline shares never hold an SQLite cursor.
    let routes = {
        let connection = open_catalog_reader(database).map_err(PublicError::database)?;
        let mut query = connection.prepare(ROUTES).map_err(PublicError::database)?;
        file_ids
            .iter()
            .map(|id| {
                query
                    .query_map([id], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?
                    .collect::<rusqlite::Result<Vec<Route>>>()
            })
            .collect::<rusqlite::Result<Vec<_>>>()
            .map_err(PublicError::database)?
    };
    let mut seen = HashSet::new();
    let mut resolved = Vec::new();
    for rows in routes {
        let path = resolve_source(&rows)?;
        if seen.insert(path.clone()) {
            resolved.push(path);
        }
    }
    Ok(resolved)
}

fn safe_absolute(path: &Path) -> bool {
    path.is_absolute()
        && path.components().all(|component| match component {
            Component::ParentDir => false,
            Component::Normal(part) if cfg!(windows) => !part.to_string_lossy().contains(':'),
            _ => true,
        })
}

fn same_component(left: Component<'_>, right: Component<'_>) -> bool {
    if cfg!(windows) {
        let key = |component: Component<'_>| {
            component.as_os_str().to_string_lossy().replace('/', "\\").to_lowercase()
        };
        key(left) == key(right)
    } else {
        left == right
    }
}

fn resolve_source(rows: &[Route]) -> Result<PathBuf, PublicError> {
    let Some((indexed, _, _)) = rows.first() else {
        return Err(PublicError::operation("素材已不在索引中"));
    };
    let mut parts = indexed.rsplit(['/', '\\']);
    if parts.next().is_some_and(|name| name.starts_with("._"))
        || parts.any(|name| name.eq_ignore_ascii_case("__MACOSX"))
    {
        return Err(PublicError::operation(
            "这是 macOS 附属文件，不是音频。请选原始音频。",
        ));
    }
    let source = Path::new(indexed);
    let mut candidates = Vec::new();
    if safe_absolute(source) {
        if source.is_file() {
            return Ok(source.to_owned());
        }
        for (_, original, replacement) in rows {
            let (Some(original), Some(replacement)) = (original, replacement) else {
                continue;
            };
            let (root, target) = (Path::new(original), Path::new(replacement));
            if !safe_absolute(root) || !safe_absolute(target) {
                continue;
            }
            let mut suffix = source.components();
            let mut length = 0;
            if root.components().all(|part| {
                length += 1;
                suffix.next().is_some_and(|other| same_component(part, other))
            }) && !suffix.as_path().as_os_str().is_empty() {
                candidates.push((length, target.join(suffix.as_path())));
            }
        }
    }
    candidates.sort_by_key(|(length, _)| std::cmp::Reverse(*length));
    for (_, path) in &candidates {
        if path.is_file() {
            return Ok(path.clone());
        }
    }
    let attempted = if candidates.is_empty() {
        "；尚无匹配的替代路径映射".to_owned()
    } else {
        let paths = candidates.iter().take(3).map(|(_, path)| path.to_string_lossy())
            .collect::<Vec<_>>().join("；");
        format!("；已检查替代路径: {paths}")
    };
    Err(PublicError {
        code: "source_unavailable",
        message: format!("素材路径不可用，请检查映射盘或网络连接: {indexed}{attempted}。索引已保留。"),
        retryable: true,
    })
}
