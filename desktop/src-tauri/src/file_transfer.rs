use crate::transfer_intent::IntentPermit;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TransferStatus {
    Dropped,
    Cancelled,
    Copied,
    NotStarted,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
pub struct TransferOutcome {
    pub status: TransferStatus,
    pub effect: u32,
}

impl TransferOutcome {
    pub const fn not_started() -> Self {
        Self {
            status: TransferStatus::NotStarted,
            effect: 0,
        }
    }
}

static TRANSFER_ACTIVE: AtomicBool = AtomicBool::new(false);

pub struct TransferReservation(());

impl TransferReservation {
    pub fn try_acquire() -> Option<Self> {
        TRANSFER_ACTIVE
            .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
            .ok()
            .map(|_| Self(()))
    }
}

impl Drop for TransferReservation {
    fn drop(&mut self) {
        TRANSFER_ACTIVE.store(false, Ordering::Release);
    }
}

pub fn resolve_clip(data_root: &Path, token: &str) -> Result<PathBuf, String> {
    let identifier = uuid::Uuid::parse_str(token).map_err(|_| "裁剪片段标识无效")?;
    if identifier.to_string() != token {
        return Err("裁剪片段标识无效".into());
    }
    let root = data_root
        .canonicalize()
        .map_err(|error| error.to_string())?;
    let directory = root.join("exports").join("clips").join(token);
    let directory = directory
        .canonicalize()
        .map_err(|error| error.to_string())?;
    if directory != root.join("exports").join("clips").join(token) {
        return Err("裁剪片段目录不在个人数据范围内".into());
    }
    let manifest_path = directory.join("artifact.json");
    if manifest_path
        .canonicalize()
        .map_err(|error| error.to_string())?
        .parent()
        != Some(directory.as_path())
    {
        return Err("裁剪片段清单越出所属目录".into());
    }
    let metadata = manifest_path
        .metadata()
        .map_err(|error| error.to_string())?;
    if metadata.len() > 65_536 || !metadata.is_file() {
        return Err("裁剪片段清单无效".into());
    }
    let manifest: serde_json::Value =
        serde_json::from_slice(&std::fs::read(manifest_path).map_err(|error| error.to_string())?)
            .map_err(|error| error.to_string())?;
    let name = manifest["fileName"].as_str().ok_or("裁剪片段文件名缺失")?;
    if manifest["token"].as_str() != Some(token)
        || name.contains(['/', '\\', ':'])
        || !name.ends_with(".wav")
        || Path::new(name).components().count() != 1
    {
        return Err("裁剪片段清单与文件不匹配".into());
    }
    let path = directory
        .join(name)
        .canonicalize()
        .map_err(|error| error.to_string())?;
    if path.parent() != Some(directory.as_path()) {
        return Err("裁剪片段越出所属目录".into());
    }
    let metadata = path.metadata().map_err(|error| error.to_string())?;
    if !metadata.is_file()
        || metadata.len() == 0
        || manifest["bytes"].as_u64() != Some(metadata.len())
    {
        return Err("裁剪片段已变化或生成未完成，请重新准备".into());
    }
    Ok(path)
}

#[cfg(windows)]
mod native {
    use super::*;
    use std::os::windows::ffi::OsStrExt;
    use windows::{
        Win32::{
            Foundation::{
                DATA_S_SAMEFORMATETC, DRAGDROP_S_CANCEL, DRAGDROP_S_DROP,
                DRAGDROP_S_USEDEFAULTCURSORS, DV_E_DVASPECT, DV_E_DVTARGETDEVICE, DV_E_FORMATETC,
                DV_E_LINDEX, DV_E_TYMED, E_NOTIMPL, E_OUTOFMEMORY, E_POINTER, GlobalFree,
                OLE_E_ADVISENOTSUPPORTED, S_OK,
            },
            System::{
                Com::{
                    DATADIR_GET, DVASPECT_CONTENT, FORMATETC, IAdviseSink, IDataObject,
                    IDataObject_Impl, IEnumFORMATETC, IEnumSTATDATA, STGMEDIUM, STGMEDIUM_0,
                    TYMED_HGLOBAL,
                },
                Memory::{GMEM_MOVEABLE, GMEM_ZEROINIT, GlobalAlloc, GlobalLock, GlobalUnlock},
                Ole::{
                    CF_HDROP, DROPEFFECT, DROPEFFECT_COPY, DoDragDrop, IDropSource,
                    IDropSource_Impl, OleFlushClipboard, OleInitialize, OleSetClipboard,
                    OleUninitialize,
                },
                SystemServices::{MK_LBUTTON, MODIFIERKEYS_FLAGS},
            },
            UI::{
                Input::KeyboardAndMouse::{GetAsyncKeyState, VK_LBUTTON},
                Shell::{DROPFILES, SHCreateStdEnumFmtEtc},
            },
        },
        core::{BOOL, HRESULT, HSTRING, implement},
    };

    #[implement(IDropSource)]
    struct FileDropSource;

    impl IDropSource_Impl for FileDropSource_Impl {
        fn QueryContinueDrag(&self, escape: BOOL, keys: MODIFIERKEYS_FLAGS) -> HRESULT {
            if escape.as_bool() {
                DRAGDROP_S_CANCEL
            } else if keys.0 & MK_LBUTTON.0 == 0 {
                DRAGDROP_S_DROP
            } else {
                S_OK
            }
        }

        fn GiveFeedback(&self, _effect: DROPEFFECT) -> HRESULT {
            DRAGDROP_S_USEDEFAULTCURSORS
        }
    }

    struct OleGuard;
    impl Drop for OleGuard {
        fn drop(&mut self) {
            unsafe {
                OleUninitialize();
            }
        }
    }

    fn shell_path(path: &Path) -> HSTRING {
        let wide: Vec<u16> = path.as_os_str().encode_wide().collect();
        let verbatim: Vec<u16> = r"\\?\".encode_utf16().collect();
        let unc: Vec<u16> = r"UNC\".encode_utf16().collect();
        let normalized = if wide.starts_with(&verbatim) && wide[4..].starts_with(&unc) {
            r"\\"
                .encode_utf16()
                .chain(wide[8..].iter().copied())
                .collect::<Vec<_>>()
        } else if wide.starts_with(&verbatim) {
            wide[4..].to_vec()
        } else {
            wide
        };
        HSTRING::from_wide(&normalized)
    }

    #[test]
    fn shell_paths_preserve_unicode_and_convert_verbatim_disk_and_unc_prefixes() {
        assert_eq!(
            shell_path(Path::new(r"\\?\E:\音频 🎧.wav")).to_string_lossy(),
            r"E:\音频 🎧.wav"
        );
        assert_eq!(
            shell_path(Path::new(r"\\?\UNC\server\share\音频.wav")).to_string_lossy(),
            r"\\server\share\音频.wav"
        );
        assert_eq!(
            shell_path(Path::new(r"E:\音频.wav")).to_string_lossy(),
            r"E:\音频.wav"
        );
    }

    pub(super) fn file_format() -> FORMATETC {
        FORMATETC {
            cfFormat: CF_HDROP.0,
            ptd: std::ptr::null_mut(),
            dwAspect: DVASPECT_CONTENT.0,
            lindex: -1,
            tymed: TYMED_HGLOBAL.0 as u32,
        }
    }

    fn check_format(format: *const FORMATETC) -> HRESULT {
        let Some(format) = (unsafe { format.as_ref() }) else {
            return E_POINTER;
        };
        if format.cfFormat != CF_HDROP.0 {
            return DV_E_FORMATETC;
        }
        if format.tymed & TYMED_HGLOBAL.0 as u32 == 0 {
            return DV_E_TYMED;
        }
        if format.dwAspect != DVASPECT_CONTENT.0 {
            return DV_E_DVASPECT;
        }
        if format.lindex != -1 {
            return DV_E_LINDEX;
        }
        if !format.ptd.is_null() {
            return DV_E_DVTARGETDEVICE;
        }
        S_OK
    }

    #[implement(IDataObject)]
    struct FileDataObject {
        payload: Vec<u8>,
    }

    impl IDataObject_Impl for FileDataObject_Impl {
        fn GetData(&self, format: *const FORMATETC) -> windows::core::Result<STGMEDIUM> {
            check_format(format).ok()?;
            unsafe {
                let memory = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, self.payload.len())?;
                let destination = GlobalLock(memory);
                if destination.is_null() {
                    let _ = GlobalFree(Some(memory));
                    return Err(E_OUTOFMEMORY.into());
                }
                std::ptr::copy_nonoverlapping(
                    self.payload.as_ptr(),
                    destination.cast(),
                    self.payload.len(),
                );
                let _ = GlobalUnlock(memory);
                Ok(STGMEDIUM {
                    tymed: TYMED_HGLOBAL.0 as u32,
                    u: STGMEDIUM_0 { hGlobal: memory },
                    pUnkForRelease: std::mem::ManuallyDrop::new(None),
                })
            }
        }

        fn GetDataHere(
            &self,
            _format: *const FORMATETC,
            _medium: *mut STGMEDIUM,
        ) -> windows::core::Result<()> {
            Err(E_NOTIMPL.into())
        }

        fn QueryGetData(&self, format: *const FORMATETC) -> HRESULT {
            check_format(format)
        }

        fn GetCanonicalFormatEtc(
            &self,
            input: *const FORMATETC,
            output: *mut FORMATETC,
        ) -> HRESULT {
            if output.is_null() {
                return E_POINTER;
            }
            let status = check_format(input);
            unsafe {
                (*output).ptd = std::ptr::null_mut();
            }
            if status.is_err() {
                return status;
            }
            unsafe {
                output.write(input.read());
            }
            DATA_S_SAMEFORMATETC
        }

        fn SetData(
            &self,
            _format: *const FORMATETC,
            _medium: *const STGMEDIUM,
            _release: BOOL,
        ) -> windows::core::Result<()> {
            Err(E_NOTIMPL.into())
        }

        fn EnumFormatEtc(&self, direction: u32) -> windows::core::Result<IEnumFORMATETC> {
            if direction != DATADIR_GET.0 as u32 {
                return Err(E_NOTIMPL.into());
            }
            unsafe { SHCreateStdEnumFmtEtc(&[file_format()]) }
        }

        fn DAdvise(
            &self,
            _format: *const FORMATETC,
            _flags: u32,
            _sink: windows_core::Ref<'_, IAdviseSink>,
        ) -> windows::core::Result<u32> {
            Err(OLE_E_ADVISENOTSUPPORTED.into())
        }

        fn DUnadvise(&self, _connection: u32) -> windows::core::Result<()> {
            Err(OLE_E_ADVISENOTSUPPORTED.into())
        }

        fn EnumDAdvise(&self) -> windows::core::Result<IEnumSTATDATA> {
            Err(OLE_E_ADVISENOTSUPPORTED.into())
        }
    }

    pub(super) fn create_data_object(paths: &[PathBuf]) -> Result<IDataObject, String> {
        if paths.is_empty() || paths.len() > 500 {
            return Err("Select between 1 and 500 files".into());
        }
        let mut payload = vec![0u8; std::mem::size_of::<DROPFILES>()];
        payload[..4].copy_from_slice(&(std::mem::size_of::<DROPFILES>() as u32).to_le_bytes());
        let wide_flag = std::mem::offset_of!(DROPFILES, fWide);
        payload[wide_flag..wide_flag + 4].copy_from_slice(&1u32.to_le_bytes());
        for path in paths {
            if !path.is_absolute() {
                return Err("Transfer paths must be absolute".into());
            }
            let path = shell_path(path);
            if !Path::new(&path.to_os_string()).is_absolute() {
                return Err("Transfer path must name a fully qualified filesystem file".into());
            }
            let wide: &[u16] = &path;
            if wide.is_empty() || wide.len() >= 32767 || wide.contains(&0) {
                return Err("Transfer path is invalid or too long".into());
            }
            for unit in wide.iter().copied().chain(std::iter::once(0)) {
                payload.extend_from_slice(&unit.to_le_bytes());
            }
        }
        payload.extend_from_slice(&0u16.to_le_bytes());
        Ok(FileDataObject { payload }.into())
    }

    pub(super) fn drag_outcome(
        status: HRESULT,
        effect: DROPEFFECT,
    ) -> Result<TransferOutcome, String> {
        status
            .ok()
            .map_err(|error| format!("DoDragDrop: {error}"))?;
        if status == DRAGDROP_S_CANCEL || effect.0 & DROPEFFECT_COPY.0 == 0 {
            return Ok(TransferOutcome {
                status: TransferStatus::Cancelled,
                effect: 0,
            });
        }
        if status != DRAGDROP_S_DROP && status != S_OK {
            return Err(format!("DoDragDrop returned unexpected status: {status:?}"));
        }
        Ok(TransferOutcome {
            status: TransferStatus::Dropped,
            effect: effect.0,
        })
    }

    pub(super) fn begin_drag(
        mut button_down: impl FnMut() -> bool,
        prepare: impl FnOnce() -> Result<IDataObject, String>,
        perform: impl FnOnce(&IDataObject) -> Result<TransferOutcome, String>,
    ) -> Result<TransferOutcome, String> {
        if !button_down() {
            return Ok(TransferOutcome::not_started());
        }
        let data = prepare()?;
        if !button_down() {
            return Ok(TransferOutcome::not_started());
        }
        perform(&data)
    }

    pub(super) fn begin_intended_drag(
        mut button_down: impl FnMut() -> bool,
        intent: &IntentPermit,
        prepare: impl FnOnce() -> Result<IDataObject, String>,
        perform: impl FnOnce(&IDataObject) -> Result<TransferOutcome, String>,
    ) -> Result<TransferOutcome, String> {
        begin_drag(
            || button_down() && intent.is_pending(),
            prepare,
            |data| {
                if intent.try_start() {
                    perform(data)
                } else {
                    Ok(TransferOutcome::not_started())
                }
            },
        )
    }

    pub fn transfer(
        paths: Vec<PathBuf>,
        clipboard: bool,
        intent: Option<IntentPermit>,
    ) -> Result<TransferOutcome, String> {
        unsafe {
            OleInitialize(None).map_err(|error| format!("OleInitialize: {error}"))?;
            let _guard = OleGuard;
            if clipboard {
                let data = create_data_object(&paths)?;
                OleSetClipboard(&data).map_err(|error| format!("OleSetClipboard: {error}"))?;
                OleFlushClipboard().map_err(|error| format!("OleFlushClipboard: {error}"))?;
                Ok(TransferOutcome {
                    status: TransferStatus::Copied,
                    effect: DROPEFFECT_COPY.0,
                })
            } else {
                let Some(intent) = intent else {
                    return Ok(TransferOutcome::not_started());
                };
                begin_intended_drag(
                    || GetAsyncKeyState(VK_LBUTTON.0 as i32) < 0,
                    &intent,
                    || create_data_object(&paths),
                    |data| {
                        let source: IDropSource = FileDropSource.into();
                        let mut effect = DROPEFFECT::default();
                        let status = DoDragDrop(data, &source, DROPEFFECT_COPY, &mut effect);
                        drag_outcome(status, effect)
                    },
                )
            }
        }
    }
}

pub fn transfer(paths: Vec<PathBuf>, clipboard: bool) -> Result<TransferOutcome, String> {
    let Some(reservation) = TransferReservation::try_acquire() else {
        return Ok(TransferOutcome::not_started());
    };
    transfer_reserved(paths, clipboard, reservation, None)
}

pub(crate) fn transfer_reserved(
    paths: Vec<PathBuf>,
    clipboard: bool,
    _reservation: TransferReservation,
    intent: Option<IntentPermit>,
) -> Result<TransferOutcome, String> {
    if !clipboard && intent.as_ref().is_none_or(|intent| !intent.is_pending()) {
        return Ok(TransferOutcome::not_started());
    }
    #[cfg(windows)]
    {
        native::transfer(paths, clipboard, intent)
    }
    #[cfg(not(windows))]
    {
        let _ = (paths, clipboard, intent);
        Err("Native transfer is available on Windows".into())
    }
}

#[cfg(test)]
mod drag_contract_tests {
    #[test]
    fn native_payload_does_not_pass_absolute_pidls_as_children() {
        let source = include_str!("file_transfer.rs")
            .split("#[cfg(test)]\nmod drag_contract_tests")
            .next()
            .unwrap();
        assert!(!source.contains("SHCreateDataObject(None, Some(&items.0), None)"));
    }

    #[test]
    fn native_drag_does_not_discard_hresult() {
        let source = include_str!("file_transfer.rs")
            .split("#[cfg(test)]\nmod drag_contract_tests")
            .next()
            .unwrap();
        assert!(!source.contains(
            "DoDragDrop(&data, &source, DROPEFFECT_COPY, &mut effect)\n                    .ok()"
        ));
    }

    #[test]
    fn native_drag_checks_physical_button_before_entering_ole() {
        let source = include_str!("file_transfer.rs")
            .split("#[cfg(test)]\nmod drag_contract_tests")
            .next()
            .unwrap();
        assert!(source.contains("GetAsyncKeyState"));
    }

    #[test]
    fn native_commands_reserve_single_flight_before_queueing() {
        let source = include_str!("commands.rs");
        for name in [
            "pub async fn transfer_files(",
            "pub async fn transfer_clip(",
        ] {
            let command = source
                .split(name)
                .nth(1)
                .unwrap()
                .split("#[tauri::command]")
                .next()
                .unwrap();
            let reservation = command.find("TransferReservation::try_acquire()");
            assert!(reservation.is_some());
            assert!(reservation.unwrap() < command.find("app.run_on_main_thread").unwrap());
            let compact: String = command.split_whitespace().collect();
            assert!(compact.contains("state.transfer_intents.register"));
            assert!(command.contains("drag_intent: Option<DragIntent>"));
            assert!(command.contains("spawn_blocking(move ||"));
        }
    }

    #[test]
    fn transfer_outcomes_serialize_to_the_exact_frontend_contract() {
        use super::{TransferOutcome, TransferStatus};
        for (status, name, effect) in [
            (TransferStatus::Dropped, "dropped", 1),
            (TransferStatus::Cancelled, "cancelled", 0),
            (TransferStatus::Copied, "copied", 1),
            (TransferStatus::NotStarted, "not_started", 0),
        ] {
            assert_eq!(
                serde_json::to_value(TransferOutcome { status, effect }).unwrap(),
                serde_json::json!({"status": name, "effect": effect})
            );
        }
    }

    #[test]
    fn reservation_excludes_competing_begin_and_releases_on_error_and_unwind() {
        use super::TransferReservation;
        let reservation = TransferReservation::try_acquire().unwrap();
        assert!(TransferReservation::try_acquire().is_none());
        std::thread::spawn(|| assert!(TransferReservation::try_acquire().is_none()))
            .join()
            .unwrap();
        drop(reservation);
        let failure: Result<(), &str> = {
            let _reservation = TransferReservation::try_acquire().unwrap();
            Err("injected failure")
        };
        assert!(failure.is_err());
        assert!(
            std::panic::catch_unwind(|| {
                let _reservation = TransferReservation::try_acquire().unwrap();
                panic!("injected unwind");
            })
            .is_err()
        );
        let reservation = TransferReservation::try_acquire().unwrap();
        let queued = move || drop(reservation);
        drop(queued);
        assert!(TransferReservation::try_acquire().is_some());
    }
}

#[cfg(all(test, windows))]
mod native_drag_behavior_tests {
    use super::{TransferOutcome, TransferStatus, native::*};
    use std::{cell::Cell, path::PathBuf};
    use windows::Win32::{
        Foundation::{
            DATA_S_SAMEFORMATETC, DRAGDROP_S_CANCEL, DRAGDROP_S_DROP, E_FAIL, E_POINTER, S_FALSE,
            S_OK,
        },
        System::{
            Com::{DATADIR_GET, DVASPECT_CONTENT, FORMATETC, TYMED_HGLOBAL, TYMED_ISTREAM},
            Memory::{GlobalLock, GlobalSize, GlobalUnlock},
            Ole::{DROPEFFECT_COPY, DROPEFFECT_MOVE, DROPEFFECT_NONE, ReleaseStgMedium},
        },
        UI::Shell::{DROPFILES, DragQueryFileW, HDROP},
    };

    fn copied() -> TransferOutcome {
        TransferOutcome {
            status: TransferStatus::Dropped,
            effect: 1,
        }
    }

    fn pending_intent() -> (
        std::sync::Arc<crate::transfer_intent::IntentRegistry>,
        crate::transfer_intent::DragIntent,
        crate::transfer_intent::IntentPermit,
    ) {
        use crate::transfer_intent::IntentRegistry;
        let registry = std::sync::Arc::new(IntentRegistry::default());
        let intent = registry.issue().unwrap();
        let permit = registry.register(intent.clone()).unwrap().unwrap();
        (registry, intent, permit)
    }

    #[test]
    fn revoked_queue_never_prepares_even_when_button_is_down_again() {
        let (registry, intent, permit) = pending_intent();
        registry.cancel(intent).unwrap();
        assert_eq!(
            begin_intended_drag(
                || true,
                &permit,
                || panic!("revoked gesture must not prepare"),
                |_| panic!("new press must not revive old gesture"),
            )
            .unwrap(),
            TransferOutcome::not_started()
        );
    }

    #[test]
    fn cancellation_while_building_payload_prevents_native_entry() {
        let (registry, intent, permit) = pending_intent();
        assert_eq!(
            begin_intended_drag(
                || true,
                &permit,
                || {
                    registry.cancel(intent).unwrap();
                    create_data_object(&[PathBuf::from(r"E:\synthetic\clip.wav")])
                },
                |_| panic!("cancelled payload must not enter OLE"),
            )
            .unwrap(),
            TransferOutcome::not_started()
        );
    }

    #[test]
    fn valid_intent_starts_once_and_late_cancel_preserves_receiver_outcome() {
        let (registry, intent, permit) = pending_intent();
        let outcome = begin_intended_drag(
            || true,
            &permit,
            || create_data_object(&[PathBuf::from(r"E:\synthetic\clip.wav")]),
            |_| {
                registry.cancel(intent).unwrap();
                Ok(copied())
            },
        )
        .unwrap();
        assert_eq!(outcome, copied());
        assert_eq!(
            begin_intended_drag(
                || true,
                &permit,
                || panic!("consumed intent must not prepare again"),
                |_| panic!("consumed intent must not start again"),
            )
            .unwrap(),
            TransferOutcome::not_started()
        );
    }

    #[test]
    fn drop_status_requires_an_accepted_copy_and_preserves_cancellation() {
        assert_eq!(
            drag_outcome(DRAGDROP_S_DROP, DROPEFFECT_COPY).unwrap(),
            copied()
        );
        assert_eq!(drag_outcome(S_OK, DROPEFFECT_COPY).unwrap(), copied());
        for (status, effect) in [
            (DRAGDROP_S_DROP, DROPEFFECT_NONE),
            (DRAGDROP_S_DROP, DROPEFFECT_MOVE),
            (DRAGDROP_S_CANCEL, DROPEFFECT_COPY),
            (S_FALSE, DROPEFFECT_NONE),
        ] {
            assert_eq!(
                drag_outcome(status, effect).unwrap(),
                TransferOutcome {
                    status: TransferStatus::Cancelled,
                    effect: 0
                }
            );
        }
        assert!(
            drag_outcome(E_FAIL, DROPEFFECT_NONE)
                .unwrap_err()
                .contains("DoDragDrop")
        );
        assert!(drag_outcome(S_FALSE, DROPEFFECT_COPY).is_err());
    }

    #[test]
    fn released_button_never_prepares_or_starts_native_drag() {
        let outcome = begin_drag(
            || false,
            || panic!("must not prepare"),
            |_| panic!("must not drag"),
        )
        .unwrap();
        assert_eq!(outcome, TransferOutcome::not_started());
    }

    #[test]
    fn release_during_preparation_prevents_native_entry() {
        let held = Cell::new(true);
        let outcome = begin_drag(
            || held.get(),
            || {
                held.set(false);
                create_data_object(&[PathBuf::from(r"E:\fixture.wav")])
            },
            |_| panic!("must not enter OLE after release"),
        )
        .unwrap();
        assert_eq!(outcome, TransferOutcome::not_started());
    }

    #[test]
    fn held_button_starts_once_and_propagates_prepare_and_drag_errors() {
        let calls = Cell::new(0);
        let outcome = begin_drag(
            || true,
            || create_data_object(&[PathBuf::from(r"E:\fixture.wav")]),
            |_| {
                calls.set(calls.get() + 1);
                Ok(copied())
            },
        )
        .unwrap();
        assert_eq!(outcome, copied());
        assert_eq!(calls.get(), 1);
        assert_eq!(
            begin_drag(
                || true,
                || Err("prepare failure".into()),
                |_| panic!("unexpected drag")
            )
            .unwrap_err(),
            "prepare failure"
        );
        assert_eq!(
            begin_drag(
                || true,
                || create_data_object(&[PathBuf::from(r"E:\fixture.wav")]),
                |_| Err("drag failure".into())
            )
            .unwrap_err(),
            "drag failure"
        );
    }

    #[test]
    fn file_object_roundtrips_multiple_parents_unicode_unc_and_long_paths_after_owner_drop() {
        let long_path = format!(r"E:\{}\tail.wav", "nested\\".repeat(55));
        let paths = vec![
            PathBuf::from(r"\\?\E:\folder one\音频 🎧.wav"),
            PathBuf::from(r"F:\other\file.wav"),
            PathBuf::from(r"\\?\UNC\server\share\中文.wav"),
            PathBuf::from(&long_path),
        ];
        let expected = [
            r"E:\folder one\音频 🎧.wav".to_string(),
            r"F:\other\file.wav".into(),
            r"\\server\share\中文.wav".into(),
            long_path,
        ];
        let data = create_data_object(&paths).unwrap();
        drop(paths);
        let format = file_format();
        unsafe {
            assert_eq!(data.QueryGetData(&format), S_OK);
            let mut first = data.GetData(&format).unwrap();
            let mut second = data.GetData(&format).unwrap();
            let handle = first.u.hGlobal;
            assert_ne!(handle, second.u.hGlobal);
            let memory = GlobalLock(handle);
            assert!(!memory.is_null());
            let header = memory.cast::<DROPFILES>().read_unaligned();
            let offset = header.pFiles;
            assert_eq!(offset as usize, std::mem::size_of::<DROPFILES>());
            let wide = header.fWide;
            assert!(wide.as_bool());
            let size = GlobalSize(handle);
            let bytes = std::slice::from_raw_parts(memory.cast::<u8>(), size);
            assert_eq!(&bytes[size - 4..], &[0, 0, 0, 0]);
            let _ = GlobalUnlock(handle);
            ReleaseStgMedium(&mut first);
            drop(data);
            let drop_handle = HDROP(second.u.hGlobal.0);
            assert_eq!(
                DragQueryFileW(drop_handle, u32::MAX, None),
                expected.len() as u32
            );
            for (index, path) in expected.iter().enumerate() {
                let length = DragQueryFileW(drop_handle, index as u32, None);
                let mut buffer = vec![0u16; length as usize + 1];
                assert_eq!(
                    DragQueryFileW(drop_handle, index as u32, Some(&mut buffer)),
                    length
                );
                assert_eq!(
                    String::from_utf16(&buffer[..length as usize]).unwrap(),
                    *path
                );
            }
            ReleaseStgMedium(&mut second);
        }
    }

    #[test]
    fn source_path_mapping_supplies_the_native_hdrop_payload() {
        use crate::{db::open_database, source_path::resolve_batch};
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        let database = root.join("app.sqlite3");
        let connection = open_database(&database).unwrap();
        let offline = root.join("offline");
        let indexed = offline.join("Impacts").join("音效.wav");
        let broad = root.join("broad");
        let specific = root.join("specific");
        let unrelated = root.join("another-library");
        let file = specific.join("音效.wav");
        let alternate = broad.join("Impacts").join("音效.wav");
        for path in [&file, &alternate, &unrelated.join("音效.wav")] {
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, b"fixture").unwrap();
        }
        connection.execute(
            "INSERT INTO libraries(id,name,root_path,created_at,updated_at)
             VALUES('a','A',?1,'now','now'),('b','B',?2,'now','now')",
            rusqlite::params![offline.to_str().unwrap(), unrelated.to_str().unwrap()],
        ).unwrap();
        connection.execute(
            "INSERT INTO audio_files(id,library_id,path,file_name,stem,extension,parent_path,size_bytes,modified_ns,created_at)
             VALUES(1,'a',?1,'fixture.wav','fixture','wav',?2,7,0,'now')",
            rusqlite::params![indexed.to_str().unwrap(), indexed.parent().unwrap().to_str().unwrap()],
        ).unwrap();
        for (library, old, new) in [
            ("a", offline.clone(), broad),
            ("a", offline.join("impacts"), specific),
            ("b", indexed.parent().unwrap().to_owned(), unrelated),
        ] {
            connection.execute(
                "INSERT INTO path_aliases VALUES(?1,?2,?3)",
                rusqlite::params![library, old.to_str().unwrap(), new.to_str().unwrap()],
            ).unwrap();
        }
        let resolved = resolve_batch(&database, &[1, 1]).unwrap();
        assert_eq!(resolved, [file.clone()]);
        let data = create_data_object(&resolved).unwrap();
        unsafe {
            let mut medium = data.GetData(&file_format()).unwrap();
            let drop_handle = HDROP(medium.u.hGlobal.0);
            let count = DragQueryFileW(drop_handle, u32::MAX, None);
            let length = DragQueryFileW(drop_handle, 0, None);
            let mut buffer = vec![0u16; length as usize + 1];
            DragQueryFileW(drop_handle, 0, Some(&mut buffer));
            ReleaseStgMedium(&mut medium);
            assert_eq!(count, 1);
            assert_eq!(String::from_utf16(&buffer[..length as usize]).unwrap(), file.to_str().unwrap());
        }
        std::fs::remove_file(&file).unwrap();
        assert_eq!(resolve_batch(&database, &[1]).unwrap(), [alternate.clone()]);
        std::fs::create_dir_all(indexed.parent().unwrap()).unwrap();
        std::fs::write(&indexed, b"original").unwrap();
        assert_eq!(resolve_batch(&database, &[1]).unwrap(), [indexed.clone()]);
        std::fs::remove_file(&indexed).unwrap();
        std::fs::remove_file(&alternate).unwrap();
        let error = resolve_batch(&database, &[1]).unwrap_err();
        assert_eq!(error.code, "source_unavailable");
        assert!(error.retryable);
        assert!(error.message.contains(file.to_str().unwrap()));
        let stored: String = connection.query_row(
            "SELECT path FROM audio_files WHERE id=1", [], |row| row.get(0)
        ).unwrap();
        assert_eq!(stored, indexed.to_str().unwrap());
    }

    #[test]
    #[ignore = "Run with the frozen-worker fixture via verify-clip-handoff.py"]
    fn frozen_worker_artifacts_are_native_hdrop_files() {
        let evidence_path = std::env::var_os("SFX_QA_CLIP_HANDOFF").expect("frozen worker fixture");
        let evidence: serde_json::Value =
            serde_json::from_slice(&std::fs::read(evidence_path).unwrap()).unwrap();
        let root = std::path::Path::new(evidence["dataRoot"].as_str().unwrap());
        let clips = evidence["clips"].as_array().unwrap();
        assert_eq!(clips.len(), 2);
        assert_eq!(clips[0]["channel"], "left");
        assert_eq!(clips[1]["channel"], "right");
        let mut entries: Vec<(PathBuf, PathBuf)> = clips
            .iter()
            .map(|clip| {
                let resolved = super::resolve_clip(root, clip["token"].as_str().unwrap()).unwrap();
                let expected = PathBuf::from(clip["path"].as_str().unwrap());
                (resolved, expected)
            })
            .collect();
        let raw = crate::source_path::resolve_batch(&root.join("app.sqlite3"), &[1]).unwrap();
        assert_eq!(raw.len(), 1);
        entries.push((
            raw[0].clone(),
            PathBuf::from(evidence["source"].as_str().unwrap()),
        ));
        for (resolved, expected) in entries {
            assert_eq!(
                resolved.canonicalize().unwrap(),
                expected.canonicalize().unwrap()
            );
            let data = create_data_object(&[resolved]).unwrap();
            let path = unsafe {
                let mut medium = data.GetData(&file_format()).unwrap();
                let drop = HDROP(medium.u.hGlobal.0);
                let count = DragQueryFileW(drop, u32::MAX, None);
                let length = DragQueryFileW(drop, 0, None);
                let mut name = vec![0u16; length as usize + 1];
                let copied = DragQueryFileW(drop, 0, Some(&mut name));
                ReleaseStgMedium(&mut medium);
                assert_eq!(count, 1);
                assert_eq!(copied, length);
                PathBuf::from(String::from_utf16(&name[..length as usize]).unwrap())
            };
            assert_eq!(path, expected);
            assert!(path.is_file());
        }
    }

    #[test]
    fn file_object_rejects_empty_relative_nul_and_oversized_lists() {
        assert!(create_data_object(&[]).is_err());
        for path in [
            "relative.wav",
            "E:relative.wav",
            "E:\\injected\0other.wav",
            r"\\?\GLOBALROOT\Device\fixture.wav",
        ] {
            assert!(create_data_object(&[PathBuf::from(path)]).is_err());
        }
        assert!(create_data_object(&vec![PathBuf::from(r"E:\fixture.wav"); 501]).is_err());
    }

    #[test]
    fn file_object_negotiates_only_hdrop_content_hglobal_and_enumerates_it() {
        let data = create_data_object(&[PathBuf::from(r"E:\fixture.wav")]).unwrap();
        let format = file_format();
        unsafe {
            assert_eq!(data.QueryGetData(std::ptr::null()), E_POINTER);
            for invalid in [
                FORMATETC {
                    cfFormat: 1,
                    ..format
                },
                FORMATETC {
                    tymed: TYMED_ISTREAM.0 as u32,
                    ..format
                },
                FORMATETC {
                    dwAspect: 0,
                    ..format
                },
                FORMATETC {
                    lindex: 0,
                    ..format
                },
                FORMATETC {
                    ptd: std::ptr::dangling_mut(),
                    ..format
                },
            ] {
                assert!(data.QueryGetData(&invalid).is_err());
                assert!(data.GetData(&invalid).is_err());
            }
            let accepted = FORMATETC {
                tymed: (TYMED_HGLOBAL.0 | TYMED_ISTREAM.0) as u32,
                ..format
            };
            assert_eq!(data.QueryGetData(&accepted), S_OK);
            let mut canonical = FORMATETC::default();
            assert_eq!(
                data.GetCanonicalFormatEtc(&format, &mut canonical),
                DATA_S_SAMEFORMATETC
            );
            assert!(canonical.ptd.is_null());
            assert_eq!(canonical.cfFormat, format.cfFormat);
            assert_eq!(
                data.GetCanonicalFormatEtc(&format, std::ptr::null_mut()),
                E_POINTER
            );
            let enumerator = data.EnumFormatEtc(DATADIR_GET.0 as u32).unwrap();
            let mut formats = [FORMATETC::default(); 2];
            let mut count = 0;
            assert_eq!(enumerator.Next(&mut formats, Some(&mut count)), S_FALSE);
            assert_eq!(count, 1);
            assert_eq!(formats[0].cfFormat, format.cfFormat);
            assert_eq!(formats[0].dwAspect, DVASPECT_CONTENT.0);
            assert!(data.EnumFormatEtc(2).is_err());
        }
    }
}
