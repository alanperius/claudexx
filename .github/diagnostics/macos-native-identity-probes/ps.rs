use std::io::{self, Read};
use std::process::{self, Child, Command, Stdio};

fn error_label(error: &io::Error) -> &'static str {
    match error.raw_os_error() {
        Some(1) => "eperm",
        Some(2) => "enoent",
        Some(5) => "eio",
        Some(13) => "eacces",
        Some(22) => "einval",
        _ => "other",
    }
}

fn query(child: &Child) -> String {
    let command = Command::new("/bin/ps")
        .args(["-p", &child.id().to_string(), "-o", "stat=", "-o", "lstart="])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut process = match command {
        Ok(process) => process,
        Err(error) => return format!("spawn-{}", error_label(&error)),
    };
    let status = match process.wait() {
        Ok(status) => status,
        Err(error) => match reap(&mut process) {
            Ok(()) => return format!("wait-{}", error_label(&error)),
            Err(cleanup) => return format!("ps-cleanup-{}", error_label(&cleanup)),
        },
    };
    if !status.success() {
        return match status.code() {
            Some(code @ 1..=125) => format!("exit-{code}"),
            _ => String::from("abnormal-status"),
        };
    }
    let stdout = read_pipe(process.stdout.take());
    let stderr = read_pipe(process.stderr.take());
    match (stdout, stderr) {
        (Ok(stdout), Ok(stderr)) if stdout.len() <= 1024 && stderr.is_empty() => {
            let mut rows = stdout.split(|byte| *byte == b'\n').filter(|row| !row.is_empty());
            match (rows.next(), rows.next()) {
                (Some(row), None)
                    if row.split(|byte| byte.is_ascii_whitespace()).filter(|field| !field.is_empty()).count() == 6 =>
                {
                    String::from("identity-verified")
                }
                _ => String::from("unexpected-result"),
            }
        }
        (Err(error), _) | (_, Err(error)) => format!("read-{}", error_label(&error)),
        _ => String::from("unexpected-result"),
    }
}

fn read_pipe<T: Read>(pipe: Option<T>) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    pipe.ok_or_else(|| io::Error::other("pipe missing"))?.take(1025).read_to_end(&mut bytes)?;
    Ok(bytes)
}

fn observe(child: &mut Child, stop_before_query: bool) -> io::Result<(&'static str, String)> {
    if stop_before_query {
        child.kill()?;
        child.wait()?;
    }
    if child.try_wait()?.is_some() {
        return Ok(("ended", String::from("not-attempted")));
    }
    let outcome = query(child);
    let state = if child.try_wait()?.is_none() { "active" } else { "ended-during-query" };
    Ok((state, outcome))
}

fn reap(child: &mut Child) -> io::Result<()> {
    if child.try_wait()?.is_none() {
        child.kill()?;
        child.wait()?;
    }
    Ok(())
}

fn main() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let stop_before_query = match args.as_slice() {
        [mode] if mode == "active" => false,
        [mode] if mode == "ended" => true,
        _ => process::exit(2),
    };
    let mut child = match Command::new("/bin/sleep")
        .arg("15")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(child) => child,
        Err(error) => {
            println!("setup=child-spawn-{}", error_label(&error));
            process::exit(1);
        }
    };
    let result = observe(&mut child, stop_before_query);
    let cleanup = reap(&mut child);
    if let Err(error) = cleanup {
        println!("cleanup=child-{}", error_label(&error));
        process::exit(1);
    }
    match result {
        Ok((state, outcome)) => println!("child={state} query={outcome} cleanup=reaped"),
        Err(error) => {
            println!("setup=child-status-{} cleanup=reaped", error_label(&error));
            process::exit(1);
        }
    }
}
