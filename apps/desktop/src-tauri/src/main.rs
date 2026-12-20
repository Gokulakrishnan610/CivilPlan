// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
// CivilPlan desktop shell: a native window around the React UI that also
// starts and stops the local Python engine (127.0.0.1:8765).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{Manager, RunEvent};

const ENGINE_ADDR: &str = "127.0.0.1:8765";

struct Engine(Mutex<Option<Child>>);

fn engine_running() -> bool {
    TcpStream::connect_timeout(&ENGINE_ADDR.parse().unwrap(), Duration::from_millis(300)).is_ok()
}

fn start_engine(resource_dir: Option<PathBuf>) -> std::io::Result<Option<Child>> {
    if engine_running() {
        // A dev engine is already up (e.g. started by hand): reuse it.
        return Ok(None);
    }
    let child = if cfg!(debug_assertions) {
        // Development: run the engine from source with uv.
        let engine_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../engine");
        Command::new("uv")
            .arg("run")
            .arg("--directory")
            .arg(engine_dir)
            .args(["civilplan-engine", "--port", "8765"])
            .spawn()?
    } else {
        // Release: the frozen engine folder is bundled as a resource
        // (built by scripts/build-engine-sidecar.sh).
        let dir = resource_dir
            .ok_or_else(|| std::io::Error::new(std::io::ErrorKind::NotFound, "no resource folder"))?
            .join("engine");
        let exe = dir.join(if cfg!(windows) { "civilplan-engine.exe" } else { "civilplan-engine" });
        Command::new(exe).current_dir(dir).args(["--port", "8765"]).spawn()?
    };
    Ok(Some(child))
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let child = start_engine(app.path().resource_dir().ok()).unwrap_or_else(|e| {
                eprintln!("could not start the CivilPlan engine: {e}");
                None
            });
            app.manage(Engine(Mutex::new(child)));
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building CivilPlan");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = handle.try_state::<Engine>() {
                if let Some(mut child) = state.0.lock().unwrap().take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
