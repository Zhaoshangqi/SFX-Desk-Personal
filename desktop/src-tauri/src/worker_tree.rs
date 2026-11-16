use std::{
    os::windows::io::{AsHandle, AsRawHandle, FromRawHandle, OwnedHandle},
    process::Child,
    sync::Arc,
};
use windows::Win32::{
    Foundation::WAIT_OBJECT_0,
    System::Threading::{INFINITE, WaitForSingleObject},
};
use windows::{
    Win32::{
        Foundation::HANDLE,
        System::JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
            SetInformationJobObject, TerminateJobObject,
        },
    },
    core::PCWSTR,
};

#[derive(Debug)]
pub struct WorkerTree {
    handle: Arc<OwnedHandle>,
}

impl WorkerTree {
    pub fn attach(child: &Child) -> Result<Self, String> {
        let handle =
            unsafe { CreateJobObjectW(None, PCWSTR::null()) }.map_err(|error| error.to_string())?;
        let owned = Arc::new(unsafe { OwnedHandle::from_raw_handle(handle.0) });
        let mut information = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        information.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        unsafe {
            SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &information as *const _ as _,
                std::mem::size_of_val(&information) as u32,
            )
            .map_err(|error| error.to_string())?;
            AssignProcessToJobObject(handle, HANDLE(child.as_raw_handle()))
                .map_err(|error| error.to_string())?;
        }
        let process = child
            .as_handle()
            .try_clone_to_owned()
            .map_err(|error| error.to_string())?;
        let watched_job = owned.clone();
        std::thread::Builder::new()
            .name("sfx-worker-tree-watch".into())
            .spawn(move || unsafe {
                if WaitForSingleObject(HANDLE(process.as_raw_handle()), INFINITE) == WAIT_OBJECT_0 {
                    let _ = TerminateJobObject(HANDLE(watched_job.as_raw_handle()), 1);
                }
            })
            .map_err(|error| error.to_string())?;
        Ok(Self { handle: owned })
    }
}

impl Drop for WorkerTree {
    fn drop(&mut self) {
        unsafe {
            let _ = TerminateJobObject(HANDLE(self.handle.as_raw_handle()), 1);
        }
    }
}
