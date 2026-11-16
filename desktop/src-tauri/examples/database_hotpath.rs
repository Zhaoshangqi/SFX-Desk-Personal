use std::{
    path::PathBuf,
    sync::mpsc,
    thread,
    time::{Duration, Instant},
};

use rusqlite::{Connection, OpenFlags};
use serde_json::{Value, json};
use sfx_desk_personal_core::{
    db::{open_database, open_existing_database},
    library::list_libraries,
};

fn summarize(samples: &[f64]) -> Value {
    let mut ordered = samples.to_vec();
    ordered.sort_by(f64::total_cmp);
    json!({"count": ordered.len(), "minMs": ordered[0],
        "medianMs": ordered[ordered.len() / 2],
        "p95Ms": ordered[(ordered.len() * 95).div_ceil(100) - 1],
        "maxMs": ordered[ordered.len() - 1], "samplesMs": samples})
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let database = PathBuf::from(
        std::env::args()
            .nth(1)
            .ok_or("database argument required")?,
    )
    .canonicalize()?;
    let project = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .canonicalize()?;
    let cache = project.join(".cache").canonicalize()?;
    let parent = database.parent().ok_or("database parent missing")?;
    if !parent.starts_with(&cache)
        || !parent
            .file_name()
            .and_then(|name| name.to_str())
            .is_some_and(|name| name.starts_with("db-hotpath-"))
        || database.file_name().and_then(|name| name.to_str()) != Some("app.sqlite3")
    {
        return Err("only a fresh personal db-hotpath-* QA clone is allowed".into());
    }
    let initial = open_database(&database)?;
    let files: i64 = initial.query_row(
        "SELECT count(*) FROM audio_files WHERE available=1",
        [],
        |row| row.get(0),
    )?;
    let vectors: i64 = initial.query_row("SELECT count(DISTINCT v.file_id) FROM vector_rows v JOIN vector_generations g ON g.id=v.generation_id JOIN audio_files a ON a.id=v.file_id WHERE g.state='active' AND a.available=1", [], |row| row.get(0))?;
    let libraries = list_libraries(&initial)?;
    drop(initial);
    let mut phases = Vec::new();
    for held_writer in [false, true] {
        let mut open_samples = Vec::new();
        let mut query_samples = Vec::new();
        let mut total_samples = Vec::new();
        let mut writer_active_at_return = Vec::new();
        for _sample in 0..20 {
            let (ready_sender, ready_receiver) = mpsc::channel();
            let (finished_sender, finished_receiver) = mpsc::channel();
            let writer = if held_writer {
                let writer_path = database.clone();
                Some(thread::spawn(move || {
                    let connection =
                        Connection::open_with_flags(writer_path, OpenFlags::SQLITE_OPEN_READ_WRITE)
                            .unwrap();
                    connection
                        .execute_batch("PRAGMA busy_timeout=5000; BEGIN IMMEDIATE;")
                        .unwrap();
                    ready_sender.send(()).unwrap();
                    thread::sleep(Duration::from_millis(300));
                    connection.execute_batch("ROLLBACK;").unwrap();
                    let _ = finished_sender.send(());
                }))
            } else {
                None
            };
            if held_writer {
                ready_receiver.recv()?;
            }
            let started = Instant::now();
            let connection = open_existing_database(&database)?;
            let open_ms = started.elapsed().as_secs_f64() * 1000.0;
            let query_started = Instant::now();
            let current = list_libraries(&connection)?;
            let query_ms = query_started.elapsed().as_secs_f64() * 1000.0;
            let total_ms = started.elapsed().as_secs_f64() * 1000.0;
            writer_active_at_return.push(
                held_writer
                    && matches!(finished_receiver.try_recv(), Err(mpsc::TryRecvError::Empty)),
            );
            if current.len() != libraries.len() {
                return Err("library membership changed".into());
            }
            open_samples.push(open_ms);
            query_samples.push(query_ms);
            total_samples.push(total_ms);
            drop(connection);
            if let Some(writer) = writer {
                writer.join().map_err(|_| "writer fixture panicked")?;
            }
        }
        phases.push(json!({"heldWriter": held_writer, "writerHoldMs": if held_writer {300} else {0},
            "open": summarize(&open_samples), "listLibraries": summarize(&query_samples),
            "total": summarize(&total_samples), "writerStillActiveAtReturn": writer_active_at_return}));
    }
    println!(
        "{}",
        json!({"database": database, "buildProfile": "debug", "connector": "open_existing_database",
        "availableFiles": files, "activeVectors": vectors, "libraries": libraries.len(), "phases": phases,
        "desktopControlled": false, "searchLatencyMeasured": false})
    );
    Ok(())
}
