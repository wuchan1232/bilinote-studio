//! Ends the backend together with this process, even when the shell crashes or
//! is ended in Task Manager and its own cleanup never runs. Otherwise the
//! leftover backend keeps the port and the next start fails.
use std::io;
use std::sync::OnceLock;
use windows_sys::Win32::{
    Foundation::{CloseHandle, HANDLE},
    System::{
        JobObjects::{
            AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
            SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        },
        Threading::{OpenProcess, PROCESS_SET_QUOTA, PROCESS_TERMINATE},
    },
};

struct ChildJob(HANDLE);

// The handle is only passed to thread-safe kernel calls.
unsafe impl Send for ChildJob {}
unsafe impl Sync for ChildJob {}

impl ChildJob {
    fn new() -> io::Result<Self> {
        let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
        if handle.is_null() {
            return Err(io::Error::last_os_error());
        }
        let job = Self(handle);
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = unsafe { std::mem::zeroed() };
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        let done = unsafe {
            SetInformationJobObject(
                job.0,
                JobObjectExtendedLimitInformation,
                (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
                std::mem::size_of_val(&limits) as u32,
            )
        };
        if done == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(job)
    }

    fn assign(&self, pid: u32) -> io::Result<()> {
        unsafe {
            let process = OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, pid);
            if process.is_null() {
                return Err(io::Error::last_os_error());
            }
            let done = AssignProcessToJobObject(self.0, process);
            let error = io::Error::last_os_error();
            CloseHandle(process);
            if done == 0 { Err(error) } else { Ok(()) }
        }
    }
}

impl Drop for ChildJob {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.0); }
    }
}

/// The job is never closed here: Windows closes it when this process ends.
pub fn end_with_this_process(pid: u32) -> io::Result<()> {
    static JOB: OnceLock<ChildJob> = OnceLock::new();
    if JOB.get().is_none() {
        let _ = JOB.set(ChildJob::new()?);
    }
    JOB.get().expect("job was just set").assign(pid)
}

#[cfg(test)]
mod tests {
    use super::ChildJob;
    use std::process::Command;
    use std::time::{Duration, Instant};

    #[test]
    fn closing_the_job_ends_the_assigned_process() {
        // Waits for input that never comes, so it can only end by being killed.
        let mut child = Command::new("cmd").args(["/c", "pause"])
            .stdin(std::process::Stdio::piped()).stdout(std::process::Stdio::null())
            .spawn().expect("start child");
        let job = ChildJob::new().expect("create job");
        job.assign(child.id()).expect("assign child");
        std::thread::sleep(Duration::from_millis(300));
        assert!(child.try_wait().expect("query child").is_none());

        drop(job);
        let deadline = Instant::now() + Duration::from_secs(5);
        while child.try_wait().expect("query child").is_none() {
            if Instant::now() > deadline {
                let _ = child.kill();
                panic!("the child outlived its job");
            }
            std::thread::sleep(Duration::from_millis(20));
        }
    }
}
