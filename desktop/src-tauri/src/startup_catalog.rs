use std::{collections::HashSet, fmt, path::Path};

use rusqlite::{Connection, OptionalExtension, Transaction};
use serde::{
    Deserialize, Deserializer,
    de::{self, MapAccess, SeqAccess, Visitor},
};
use serde_json::{Map, Value, json};

use crate::{db::open_existing_database, error::PublicError};

const CACHE_KEY: &str = "startup_catalog_v1";
const WORKSPACE_KEY: &str = "library_workspaces_v1";
const CACHE_BYTES: usize = 2 * 1024 * 1024;
const WORKSPACE_BYTES: usize = 1_048_576;
const CURRENT_ITEM: &str =
    "SELECT files.library_id,files.path,files.file_name,files.extension,files.parent_path,files.size_bytes
     FROM main.audio_files AS files JOIN main.libraries AS library ON library.id=files.library_id
     WHERE files.id=?1 AND files.available=1";

pub(crate) fn read_startup_catalog(database: &Path) -> Option<Value> {
    let mut connection = open_existing_database(database).ok()?;
    connection.execute_batch("PRAGMA query_only=ON;").ok()?;
    let transaction = connection.transaction().ok()?;
    read_catalog_snapshot(&transaction)
}

pub(crate) fn list_library_workspaces(database: &Path) -> Result<Value, PublicError> {
    let mut connection = open_existing_database(database).map_err(PublicError::database)?;
    connection
        .execute_batch("PRAGMA query_only=ON;")
        .map_err(PublicError::database)?;
    let transaction = connection.transaction().map_err(PublicError::database)?;
    let raw = bounded_setting(&transaction, WORKSPACE_KEY, WORKSPACE_BYTES)?;
    let state = workspace_state(raw.as_deref())?;
    Ok(json!({"workspaces": state["workspaces"], "activeId": state["activeId"]}))
}

fn read_catalog_snapshot(transaction: &Transaction<'_>) -> Option<Value> {
    let raw = bounded_setting(transaction, CACHE_KEY, CACHE_BYTES).ok()??;
    let cache = decode(&raw).ok()?;
    let object = cache.as_object()?;
    if object.get("version")?.as_u64()? != 1 {
        return None;
    }
    let revision: String = transaction
        .query_row(
            "SELECT hex(revision) FROM main.catalog_search_revisions
         WHERE id=1 AND typeof(revision)='blob' AND length(revision)=16",
            [],
            |row| row.get(0),
        )
        .ok()?;
    let schema: i64 = transaction
        .query_row("PRAGMA main.schema_version", [], |row| row.get(0))
        .ok()?;
    if object.get("revision")?.as_str()? != revision
        || object.get("schemaVersion")?.as_i64()? != schema
    {
        return None;
    }
    let workspace_raw = bounded_setting(transaction, WORKSPACE_KEY, WORKSPACE_BYTES).ok()?;
    if object.get("workspaceSettings")? != &json!(workspace_raw) {
        return None;
    }
    let state = workspace_state(workspace_raw.as_deref()).ok()?;
    let selected = if state["activeId"].is_null() {
        None
    } else {
        let group = state["workspaces"]
            .as_array()?
            .iter()
            .find(|group| group["id"] == state["activeId"])?;
        let libraries: HashSet<&str> = group["libraryIds"]
            .as_array()?
            .iter()
            .map(Value::as_str)
            .collect::<Option<_>>()?;
        let mut statement = transaction
            .prepare("SELECT EXISTS(SELECT 1 FROM main.libraries WHERE id=?1)")
            .ok()?;
        for library in &libraries {
            if !statement
                .query_row([library], |row| row.get::<_, bool>(0))
                .ok()?
            {
                return None;
            }
        }
        Some(libraries)
    };
    let results = object.get("results")?.as_array()?;
    let total = object.get("total")?.as_u64()?;
    if results.len() > 200
        || total < results.len() as u64
        || selected.as_ref().is_some_and(HashSet::is_empty) && total != 0
    {
        return None;
    }
    let mut identifiers = HashSet::new();
    let mut statement = transaction.prepare(CURRENT_ITEM).ok()?;
    for record in results {
        let identifier = record.get("id")?.as_i64()?;
        let library = record.get("libraryId")?.as_str()?;
        if identifier <= 0
            || !identifiers.insert(identifier)
            || !valid_record(record)
            || selected
                .as_ref()
                .is_some_and(|libraries| !libraries.contains(library))
        {
            return None;
        }
        let current = statement
            .query_row([identifier], |row| {
                Ok((
                    row.get::<_, String>(0)?,
                    row.get::<_, String>(1)?,
                    row.get::<_, String>(2)?,
                    row.get::<_, String>(3)?,
                    row.get::<_, String>(4)?,
                    row.get::<_, i64>(5)?,
                ))
            })
            .optional()
            .ok()??;
        for (field, expected) in [
            ("libraryId", &current.0),
            ("path", &current.1),
            ("fileName", &current.2),
            ("extension", &current.3),
            ("parentPath", &current.4),
        ] {
            if record.get(field)?.as_str()? != expected {
                return None;
            }
        }
        if record.get("sizeBytes")?.as_i64()? != current.5 {
            return None;
        }
    }
    Some(cache)
}

fn valid_record(record: &Value) -> bool {
    let Some(object) = record.as_object() else {
        return false;
    };
    if !["libraryId", "path", "fileName", "extension", "parentPath"]
        .iter()
        .all(|field| {
            object
                .get(*field)
                .is_some_and(|value| value.as_str().is_some_and(|text| !text.contains('\0')))
        })
        || !object
            .get("sizeBytes")
            .is_some_and(|value| value.as_u64().is_some())
        || object.get("available") != Some(&Value::Bool(true))
        || !object.get("score").is_some_and(nullable_number)
    {
        return false;
    }
    for field in [
        "description",
        "ucsCatid",
        "ucsCategory",
        "ucsSubcategory",
        "vendor",
        "collection",
        "favoriteNote",
    ] {
        if object.get(field).is_some_and(|value| !value.is_string()) {
            return false;
        }
    }
    for field in [
        "durationMs",
        "sampleRate",
        "channels",
        "ucsConfidence",
        "keywordScore",
        "semanticScore",
    ] {
        if object
            .get(field)
            .is_some_and(|value| !nullable_number(value))
        {
            return false;
        }
    }
    if object
        .get("favorite")
        .is_some_and(|value| !value.is_boolean())
    {
        return false;
    }
    if object.get("tags").is_some_and(|value| {
        !value
            .as_array()
            .is_some_and(|tags| tags.iter().all(Value::is_string))
    }) {
        return false;
    }
    true
}

fn nullable_number(value: &Value) -> bool {
    value.is_null() || value.as_f64().is_some_and(f64::is_finite)
}

fn invalid_settings() -> PublicError {
    PublicError::operation("素材库工作区设置格式无效、超过容量或已损坏；未扩大范围")
}

fn bounded_setting(
    connection: &Connection,
    key: &str,
    maximum: usize,
) -> Result<Option<String>, PublicError> {
    let value: Option<Option<String>> = connection
        .query_row(
            "SELECT CASE WHEN typeof(value_json)='text' AND length(CAST(value_json AS BLOB))<=?2
         THEN value_json ELSE NULL END FROM main.app_settings WHERE key=?1",
            rusqlite::params![key, maximum as i64],
            |row| row.get(0),
        )
        .optional()
        .map_err(PublicError::database)?;
    match value {
        Some(Some(raw)) => Ok(Some(raw)),
        Some(None) => Err(invalid_settings()),
        None => Ok(None),
    }
}

fn workspace_state(raw: Option<&str>) -> Result<Value, PublicError> {
    let Some(raw) = raw else {
        return Ok(json!({"version": 1, "workspaces": [], "activeId": null}));
    };
    let state = decode(raw).map_err(|_| invalid_settings())?;
    let object = state.as_object().ok_or_else(invalid_settings)?;
    if object.len() != 3
        || object.get("version").and_then(Value::as_u64) != Some(1)
        || !object.contains_key("activeId")
    {
        return Err(invalid_settings());
    }
    let groups = object
        .get("workspaces")
        .and_then(Value::as_array)
        .ok_or_else(invalid_settings)?;
    if groups.len() > 100 {
        return Err(invalid_settings());
    }
    let mut identifiers = HashSet::new();
    for group in groups {
        let fields = group.as_object().ok_or_else(invalid_settings)?;
        let identifier = fields
            .get("id")
            .and_then(canonical_uuid)
            .ok_or_else(invalid_settings)?;
        if fields.len() != 3
            || !identifiers.insert(identifier)
            || !fields
                .get("name")
                .is_some_and(|value| canonical_text(value, 120))
        {
            return Err(invalid_settings());
        }
        let libraries = fields
            .get("libraryIds")
            .and_then(Value::as_array)
            .ok_or_else(invalid_settings)?;
        if libraries.len() > 500
            || !libraries.iter().all(|value| canonical_text(value, 200))
            || !libraries
                .windows(2)
                .all(|pair| pair[0].as_str() < pair[1].as_str())
        {
            return Err(invalid_settings());
        }
    }
    if !state["activeId"].is_null()
        && !canonical_uuid(&state["activeId"])
            .is_some_and(|identifier| identifiers.contains(identifier))
    {
        return Err(invalid_settings());
    }
    Ok(state)
}

fn canonical_uuid(value: &Value) -> Option<&str> {
    let text = value.as_str()?;
    (uuid::Uuid::parse_str(text).ok()?.to_string() == text).then_some(text)
}

fn canonical_text(value: &Value, maximum: usize) -> bool {
    value.as_str().is_some_and(|text| {
        !text.is_empty()
            && text.chars().count() <= maximum
            && !text.contains('\0')
            && text.trim_matches(|character: char| {
                character.is_whitespace() || matches!(character, '\u{001c}'..='\u{001f}')
            }) == text
    })
}

struct UniqueValue(Value);

impl<'de> Deserialize<'de> for UniqueValue {
    fn deserialize<Decoder: Deserializer<'de>>(decoder: Decoder) -> Result<Self, Decoder::Error> {
        struct UniqueVisitor;
        impl<'de> Visitor<'de> for UniqueVisitor {
            type Value = UniqueValue;

            fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
                formatter.write_str("JSON without duplicate object keys")
            }

            fn visit_map<Access: MapAccess<'de>>(
                self,
                mut access: Access,
            ) -> Result<Self::Value, Access::Error> {
                let mut object = Map::new();
                while let Some((key, value)) = access.next_entry::<String, UniqueValue>()? {
                    if object.insert(key, value.0).is_some() {
                        return Err(de::Error::custom("duplicate JSON key"));
                    }
                }
                Ok(UniqueValue(Value::Object(object)))
            }

            fn visit_seq<Access: SeqAccess<'de>>(
                self,
                mut access: Access,
            ) -> Result<Self::Value, Access::Error> {
                let mut values = Vec::new();
                while let Some(value) = access.next_element::<UniqueValue>()? {
                    values.push(value.0);
                }
                Ok(UniqueValue(Value::Array(values)))
            }

            fn visit_bool<Error: de::Error>(self, value: bool) -> Result<Self::Value, Error> {
                Ok(UniqueValue(Value::Bool(value)))
            }

            fn visit_i64<Error: de::Error>(self, value: i64) -> Result<Self::Value, Error> {
                Ok(UniqueValue(value.into()))
            }

            fn visit_u64<Error: de::Error>(self, value: u64) -> Result<Self::Value, Error> {
                Ok(UniqueValue(value.into()))
            }

            fn visit_f64<Error: de::Error>(self, value: f64) -> Result<Self::Value, Error> {
                serde_json::Number::from_f64(value)
                    .map(|number| UniqueValue(Value::Number(number)))
                    .ok_or_else(|| de::Error::custom("nonfinite JSON number"))
            }

            fn visit_str<Error: de::Error>(self, value: &str) -> Result<Self::Value, Error> {
                Ok(UniqueValue(Value::String(value.to_owned())))
            }

            fn visit_unit<Error: de::Error>(self) -> Result<Self::Value, Error> {
                Ok(UniqueValue(Value::Null))
            }
        }
        decoder.deserialize_any(UniqueVisitor)
    }
}

fn decode(raw: &str) -> serde_json::Result<Value> {
    serde_json::from_str::<UniqueValue>(raw).map(|parsed| parsed.0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rusqlite::{Connection, params};
    use serde_json::json;
    use std::path::PathBuf;

    const WORKSPACE_ID: &str = "00000000-0000-0000-0000-000000000001";

    struct Fixture {
        directory: tempfile::TempDir,
        connection: Connection,
    }

    impl Fixture {
        fn new() -> Self {
            let directory = tempfile::tempdir().unwrap();
            let connection =
                crate::db::open_database(&directory.path().join("app.sqlite3")).unwrap();
            connection.execute_batch(
                "INSERT INTO libraries(id,name,root_path,created_at,updated_at)
                 VALUES('first','First','E:/synthetic-never-created/first','now','now'),
                       ('second','Second','E:/synthetic-never-created/second','now','now');
                 INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,available,created_at)
                 VALUES(1,'first','E:/synthetic-never-created/first/tone.wav','tone.wav','tone','wav','E:/synthetic-never-created/first',42,1,1,'now');
                 INSERT INTO audio_details(file_id,description) VALUES(1,'Synthetic metadata');",
            ).unwrap();
            Self {
                directory,
                connection,
            }
        }

        fn database(&self) -> PathBuf {
            self.directory.path().join("app.sqlite3")
        }

        fn setting(&self, key: &str, raw: &str) {
            self.connection
                .execute(
                    "INSERT INTO app_settings(key,value_json,updated_at) VALUES(?1,?2,'now')
                 ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                    params![key, raw],
                )
                .unwrap();
        }

        fn workspace(&self, libraries: Value) -> Value {
            let state = json!({"version": 1, "workspaces": [
                {"id": WORKSPACE_ID, "name": "Selected", "libraryIds": libraries}
            ], "activeId": WORKSPACE_ID});
            self.setting("library_workspaces_v1", &state.to_string());
            state
        }

        fn catalog(&self) -> Value {
            let revision: String = self
                .connection
                .query_row(
                    "SELECT hex(revision) FROM catalog_search_revisions WHERE id=1",
                    [],
                    |row| row.get(0),
                )
                .unwrap();
            let schema: i64 = self
                .connection
                .query_row("PRAGMA schema_version", [], |row| row.get(0))
                .unwrap();
            let workspace: Option<String> = self.connection.query_row(
                "SELECT (SELECT value_json FROM app_settings WHERE key='library_workspaces_v1')", [], |row| row.get(0),
            ).unwrap();
            json!({"version": 1, "revision": revision, "schemaVersion": schema,
            "workspaceSettings": workspace, "total": 1, "results": [{
                "id": 1, "libraryId": "first", "path": "E:/synthetic-never-created/first/tone.wav",
                "fileName": "tone.wav", "extension": "wav", "parentPath": "E:/synthetic-never-created/first",
                "sizeBytes": 42, "score": null, "durationMs": null, "sampleRate": null,
                "channels": null, "description": "Synthetic metadata", "ucsCatid": "",
                "ucsCategory": "", "ucsSubcategory": "", "ucsConfidence": null,
                "vendor": "", "collection": "", "favorite": false, "available": true,
                "keywordScore": null, "semanticScore": null
            }]})
        }

        fn publish(&self, cache: &Value) {
            self.setting("startup_catalog_v1", &cache.to_string());
        }
    }

    #[test]
    fn cache_hit_returns_original_object_without_source_files() {
        let fixture = Fixture::new();
        fixture.workspace(json!(["first"]));
        let mut cache = fixture.catalog();
        cache["producerNote"] = json!("preserve the original object");
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), Some(cache));
    }

    #[test]
    fn metadata_revision_change_invalidates_cache() {
        let fixture = Fixture::new();
        let cache = fixture.catalog();
        fixture.publish(&cache);
        assert!(read_startup_catalog(&fixture.database()).is_some());
        fixture
            .connection
            .execute(
                "UPDATE audio_details SET description='changed' WHERE file_id=1",
                [],
            )
            .unwrap();
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn deleted_or_unavailable_items_are_rejected_even_with_current_revision() {
        for change in [
            "DELETE FROM audio_files WHERE id=1",
            "UPDATE audio_files SET available=0 WHERE id=1",
        ] {
            let fixture = Fixture::new();
            fixture.publish(&fixture.catalog());
            assert!(read_startup_catalog(&fixture.database()).is_some());
            fixture.connection.execute(change, []).unwrap();
            fixture.publish(&fixture.catalog());
            assert_eq!(read_startup_catalog(&fixture.database()), None, "{change}");
        }
    }

    #[test]
    fn workspace_change_and_raw_encoding_change_invalidate_cache() {
        let fixture = Fixture::new();
        let state = fixture.workspace(json!(["first"]));
        fixture.publish(&fixture.catalog());
        assert!(read_startup_catalog(&fixture.database()).is_some());
        fixture.setting("library_workspaces_v1", &format!(" {}", state));
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        fixture.workspace(json!(["second"]));
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        fixture.publish(&fixture.catalog());
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn active_empty_workspace_accepts_only_empty_zero_total_cache() {
        let fixture = Fixture::new();
        fixture.workspace(json!([]));
        let mut cache = fixture.catalog();
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        cache["results"] = json!([]);
        cache["total"] = json!(0);
        fixture.publish(&cache);
        assert_eq!(
            read_startup_catalog(&fixture.database()),
            Some(cache.clone())
        );
        cache["total"] = json!(1);
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn inactive_workspace_does_not_restrict_global_cache() {
        let fixture = Fixture::new();
        let mut state = fixture.workspace(json!(["second"]));
        state["activeId"] = Value::Null;
        fixture.setting("library_workspaces_v1", &state.to_string());
        let cache = fixture.catalog();
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), Some(cache));
    }

    #[test]
    fn current_item_identity_and_library_membership_must_match() {
        let fixture = Fixture::new();
        let original = fixture.catalog();
        fixture.publish(&original);
        assert!(read_startup_catalog(&fixture.database()).is_some());
        for (field, value) in [
            ("id", json!(999)),
            ("libraryId", json!("second")),
            ("path", json!("E:/unrelated.wav")),
            ("fileName", json!("wrong.wav")),
            ("parentPath", json!("E:/unrelated")),
            ("extension", json!("mp3")),
            ("sizeBytes", json!(999)),
            ("available", json!(false)),
        ] {
            let mut cache = original.clone();
            cache["results"][0][field] = value;
            fixture.publish(&cache);
            assert_eq!(read_startup_catalog(&fixture.database()), None, "{field}");
        }
    }

    #[test]
    fn corrupt_cache_and_invalid_record_types_fail_closed() {
        let fixture = Fixture::new();
        let original = fixture.catalog();
        fixture.publish(&original);
        assert!(read_startup_catalog(&fixture.database()).is_some());
        for (field, value) in [
            ("version", json!(true)),
            ("version", json!(1.0)),
            ("version", json!(2)),
            ("revision", json!("not-a-token")),
            ("schemaVersion", json!(-1)),
            ("workspaceSettings", json!({})),
            ("total", json!(0)),
            ("total", json!(true)),
            ("results", json!(null)),
        ] {
            let mut cache = original.clone();
            cache[field] = value;
            fixture.publish(&cache);
            assert_eq!(read_startup_catalog(&fixture.database()), None, "{field}");
        }
        for (field, value) in [
            ("id", json!(true)),
            ("id", json!(1.0)),
            ("libraryId", json!(null)),
            ("description", json!([])),
            ("score", json!("0")),
            ("durationMs", json!("1")),
            ("favorite", json!(1)),
            ("tags", json!([1])),
        ] {
            let mut cache = original.clone();
            cache["results"][0][field] = value;
            fixture.publish(&cache);
            assert_eq!(read_startup_catalog(&fixture.database()), None, "{field}");
        }
        for raw in [
            "not-json".to_owned(),
            "[]".to_owned(),
            "null".to_owned(),
            format!("{{\"version\":1,{}", &original.to_string()[1..]),
            " ".repeat(2 * 1024 * 1024 + 1),
        ] {
            fixture.setting("startup_catalog_v1", &raw);
            assert_eq!(read_startup_catalog(&fixture.database()), None);
        }
    }

    #[test]
    fn cache_page_size_and_duplicate_ids_are_bounded() {
        let fixture = Fixture::new();
        let mut cache = fixture.catalog();
        fixture.publish(&cache);
        assert!(read_startup_catalog(&fixture.database()).is_some());
        for count in [2, 201] {
            cache["results"] = json!(vec![cache["results"][0].clone(); count]);
            cache["total"] = json!(count);
            fixture.publish(&cache);
            assert_eq!(read_startup_catalog(&fixture.database()), None);
        }
    }

    #[test]
    fn workspace_public_shape_matches_python_including_deleted_library_references() {
        let fixture = Fixture::new();
        assert_eq!(
            list_library_workspaces(&fixture.database()).unwrap(),
            json!({"workspaces": [], "activeId": null})
        );
        let state = fixture.workspace(json!(["first", "missing"]));
        assert_eq!(
            list_library_workspaces(&fixture.database()).unwrap(),
            json!({"workspaces": state["workspaces"], "activeId": WORKSPACE_ID})
        );
        let mut cache = fixture.catalog();
        cache["results"] = json!([]);
        cache["total"] = json!(0);
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn workspace_settings_corruption_is_an_error_not_all_libraries() {
        let fixture = Fixture::new();
        let valid = fixture.workspace(json!(["first"]));
        let mut invalid = vec![
            json!([]),
            json!({}),
            json!({"version":1,"workspaces":[],"activeId":WORKSPACE_ID}),
        ];
        for (field, value) in [
            ("version", json!(true)),
            ("version", json!(1.0)),
            ("activeId", json!(false)),
            ("extra", json!(null)),
            ("workspaces", json!(null)),
        ] {
            let mut state = valid.clone();
            state[field] = value;
            invalid.push(state);
        }
        for (field, value) in [
            ("id", json!("NOT-A-UUID")),
            ("id", json!("00000000000000000000000000000001")),
            ("name", json!(" trim ")),
            ("name", json!("\u{001c}trim")),
            ("name", json!("")),
            ("name", json!("x".repeat(121))),
            ("name", json!("nul\0name")),
            ("libraryIds", json!(["second", "first"])),
            ("libraryIds", json!(["first", "first"])),
            ("libraryIds", json!([true])),
            ("libraryIds", json!([" trim "])),
            ("libraryIds", json!(["x".repeat(201)])),
            ("libraryIds", json!(vec!["first"; 501])),
            ("extra", json!(1)),
        ] {
            let mut state = valid.clone();
            state["workspaces"][0][field] = value;
            invalid.push(state);
        }
        for count in [2, 101] {
            let mut state = valid.clone();
            state["workspaces"] = json!(vec![valid["workspaces"][0].clone(); count]);
            invalid.push(state);
        }
        let mut raw_values: Vec<String> = invalid.iter().map(Value::to_string).collect();
        raw_values.extend([
            "not-json".into(),
            " ".repeat(1_048_577),
            format!("{{\"version\":1,{}", &valid.to_string()[1..]),
            valid.to_string().replace(
                "\"name\":\"Selected\"",
                "\"name\":\"Other\",\"name\":\"Selected\"",
            ),
        ]);
        for raw in raw_values {
            fixture.setting("library_workspaces_v1", &raw);
            assert!(
                list_library_workspaces(&fixture.database()).is_err(),
                "accepted {}",
                &raw[..raw.len().min(100)]
            );
            fixture.publish(&fixture.catalog());
            assert_eq!(read_startup_catalog(&fixture.database()), None);
        }
    }

    #[test]
    fn workspace_character_limits_count_unicode_characters() {
        let fixture = Fixture::new();
        let mut state = fixture.workspace(json!([]));
        state["workspaces"][0]["name"] = json!("音".repeat(120));
        fixture.setting("library_workspaces_v1", &state.to_string());
        assert_eq!(
            list_library_workspaces(&fixture.database()).unwrap()["workspaces"],
            state["workspaces"]
        );
    }

    #[test]
    fn missing_or_unsupported_database_does_not_bootstrap() {
        let fixture = Fixture::new();
        let missing = fixture.directory.path().join("missing.sqlite3");
        assert_eq!(read_startup_catalog(&missing), None);
        assert!(list_library_workspaces(&missing).is_err());
        assert!(!missing.exists());
        fixture
            .connection
            .execute("INSERT INTO schema_migrations VALUES(9,'future')", [])
            .unwrap();
        fixture.publish(&fixture.catalog());
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        assert!(list_library_workspaces(&fixture.database()).is_err());
    }

    #[test]
    fn cache_miss_does_not_write_settings() {
        let fixture = Fixture::new();
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        assert_eq!(
            fixture
                .connection
                .query_row::<i64, _, _>("SELECT count(*) FROM app_settings", [], |row| row.get(0),)
                .unwrap(),
            0
        );
    }

    #[test]
    fn cache_validation_uses_one_pinned_snapshot_during_committed_changes() {
        let fixture = Fixture::new();
        fixture.workspace(json!(["first"]));
        let cache = fixture.catalog();
        fixture.publish(&cache);
        let mut reader = open_existing_database(&fixture.database()).unwrap();
        let transaction = reader.transaction().unwrap();
        assert_eq!(
            bounded_setting(&transaction, CACHE_KEY, CACHE_BYTES).unwrap(),
            Some(cache.to_string())
        );
        fixture
            .connection
            .execute(
                "UPDATE audio_details SET description='new' WHERE file_id=1",
                [],
            )
            .unwrap();
        fixture.workspace(json!(["second"]));
        assert_eq!(read_catalog_snapshot(&transaction), Some(cache));
        drop(transaction);
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn native_reads_ignore_uncommitted_writer_changes() {
        let fixture = Fixture::new();
        let cache = fixture.catalog();
        fixture.publish(&cache);
        fixture
            .connection
            .execute_batch("BEGIN IMMEDIATE;")
            .unwrap();
        fixture.setting(WORKSPACE_KEY, "broken and uncommitted");
        assert_eq!(read_startup_catalog(&fixture.database()), Some(cache));
        assert_eq!(
            list_library_workspaces(&fixture.database()).unwrap(),
            json!({"workspaces": [], "activeId": null})
        );
        fixture.connection.execute_batch("ROLLBACK;").unwrap();
    }

    #[test]
    fn cache_and_settings_byte_limits_are_inclusive_and_reject_blobs() {
        let fixture = Fixture::new();
        let state = fixture.workspace(json!(["first"]));
        let workspace_raw = state.to_string();
        let workspace_raw = format!(
            "{workspace_raw}{}",
            " ".repeat(WORKSPACE_BYTES - workspace_raw.len())
        );
        fixture.setting(WORKSPACE_KEY, &workspace_raw);
        assert!(list_library_workspaces(&fixture.database()).is_ok());
        let cache = fixture.catalog();
        let raw = cache.to_string();
        let raw = format!("{raw}{}", " ".repeat(CACHE_BYTES - raw.len()));
        fixture.setting(CACHE_KEY, &raw);
        assert_eq!(read_startup_catalog(&fixture.database()), Some(cache));
        fixture.setting(CACHE_KEY, &format!("{raw} "));
        assert_eq!(read_startup_catalog(&fixture.database()), None);
        fixture.setting(WORKSPACE_KEY, &format!("{workspace_raw} "));
        assert!(list_library_workspaces(&fixture.database()).is_err());
        for key in [CACHE_KEY, WORKSPACE_KEY] {
            fixture
                .connection
                .execute(
                    "UPDATE app_settings SET value_json=?1 WHERE key=?2",
                    params![b"{}".to_vec(), key],
                )
                .unwrap();
        }
        assert!(list_library_workspaces(&fixture.database()).is_err());
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn unique_cache_rows_accept_200_but_not_201() {
        let fixture = Fixture::new();
        fixture.connection.execute_batch(
            "WITH RECURSIVE sequence(number) AS (SELECT 2 UNION ALL SELECT number+1 FROM sequence WHERE number<201)
             INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,available,created_at)
             SELECT number,'first','E:/synthetic-never-created/first/tone' || number || '.wav',
                    'tone' || number || '.wav','tone','wav','E:/synthetic-never-created/first',42,1,1,'now' FROM sequence;",
        ).unwrap();
        let mut cache = fixture.catalog();
        let template = cache["results"][0].clone();
        for identifier in 2..=200 {
            let mut record = template.clone();
            record["id"] = json!(identifier);
            record["path"] = json!(format!(
                "E:/synthetic-never-created/first/tone{identifier}.wav"
            ));
            record["fileName"] = json!(format!("tone{identifier}.wav"));
            cache["results"].as_array_mut().unwrap().push(record);
        }
        cache["total"] = json!(201);
        fixture.publish(&cache);
        assert_eq!(
            read_startup_catalog(&fixture.database()),
            Some(cache.clone())
        );
        let mut extra = template;
        extra["id"] = json!(201);
        extra["path"] = json!("E:/synthetic-never-created/first/tone201.wav");
        extra["fileName"] = json!("tone201.wav");
        cache["results"].as_array_mut().unwrap().push(extra);
        fixture.publish(&cache);
        assert_eq!(read_startup_catalog(&fixture.database()), None);
    }

    #[test]
    fn item_validation_uses_primary_key_lookups_not_a_catalog_scan() {
        let fixture = Fixture::new();
        let mut statement = fixture
            .connection
            .prepare(&format!("EXPLAIN QUERY PLAN {CURRENT_ITEM}"))
            .unwrap();
        let plans = statement
            .query_map([1], |row| row.get::<_, String>(3))
            .unwrap()
            .collect::<rusqlite::Result<Vec<_>>>()
            .unwrap();
        assert!(
            plans.iter().all(|plan| !plan.contains("SCAN ")),
            "{plans:?}"
        );
        assert!(
            plans
                .iter()
                .any(|plan| plan.contains("INTEGER PRIMARY KEY")),
            "{plans:?}"
        );
    }

    #[test]
    fn native_commands_are_registered_without_worker_routing() {
        let source = include_str!("lib.rs");
        assert!(source.contains("commands::read_startup_catalog,"));
        assert!(source.contains("commands::list_library_workspaces,"));
        let commands = include_str!("commands.rs");
        for name in ["read_startup_catalog", "list_library_workspaces"] {
            let body = commands
                .split(&format!("pub async fn {name}("))
                .nth(1)
                .unwrap()
                .split("#[tauri::command]")
                .next()
                .unwrap();
            assert!(body.contains("spawn_blocking"));
            assert!(!body.contains("worker.request"));
        }
    }
}
