use clap::{Parser, Subcommand};
use std::env;
use std::io::{self, ErrorKind, IsTerminal};
use std::path::Path;
use std::process::{Command, ExitCode};

#[derive(Parser)]
#[command(
    version,
    about = "Open the terminal interface or check access to ~/.cortez"
)]
struct Cli {
    #[command(subcommand)]
    command: Option<Commands>,
}

#[derive(Subcommand)]
enum Commands {
    /// Check access to ~/.cortez without creating or changing it
    Status,
}

// Reserve 1 for the ordinary negative answer. Use sysexits values for errors.
const EX_USAGE: u8 = 64;
const EX_UNAVAILABLE: u8 = 69;
const EX_IOERR: u8 = 74;
const EX_NOPERM: u8 = 77;
const EX_CONFIG: u8 = 78;

fn main() -> ExitCode {
    let cli = match Cli::try_parse() {
        Ok(cli) => cli,
        Err(error) => {
            // Preserve sysexits for invalid arguments; help and version succeed.
            let code = if error.use_stderr() { EX_USAGE } else { 0 };
            if error.print().is_err() {
                return EX_IOERR.into();
            }
            return code.into();
        }
    };

    match cli.command {
        None => tui(),
        Some(Commands::Status) => status(),
    }
}

fn status() -> ExitCode {
    let Some(home) = env::home_dir().filter(|home| home.is_absolute()) else {
        eprintln!("Cannot determine the home directory.");
        return EX_CONFIG.into();
    };

    match check_directory(&home.join(".cortez")) {
        Ok(()) => {
            println!("Cortez is initialised.");
            ExitCode::SUCCESS
        }
        Err(error) if error.kind() == ErrorKind::NotFound => {
            println!("Cortez is not initialised.");
            ExitCode::FAILURE
        }
        Err(error) => {
            eprintln!("Cannot use .cortez: {error}");
            match error.kind() {
                ErrorKind::NotADirectory => EX_CONFIG,
                ErrorKind::PermissionDenied | ErrorKind::ReadOnlyFilesystem => EX_NOPERM,
                _ => EX_IOERR,
            }
            .into()
        }
    }
}

fn check_directory(path: &Path) -> io::Result<()> {
    if !path.metadata()?.is_dir() {
        return Err(ErrorKind::NotADirectory.into());
    }
    // Ask the OS for directory access without creating a probe file.
    #[cfg(unix)]
    {
        use rustix::fs::{Access, access};
        access(path, Access::READ_OK | Access::WRITE_OK | Access::EXEC_OK)?;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::OpenOptionsExt;
        use windows_sys::Win32::Storage::FileSystem::{
            FILE_ADD_FILE, FILE_FLAG_BACKUP_SEMANTICS, FILE_LIST_DIRECTORY,
        };
        std::fs::OpenOptions::new()
            .access_mode(FILE_LIST_DIRECTORY | FILE_ADD_FILE)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS)
            .open(path)?;
    }
    Ok(())
}

fn tui() -> ExitCode {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        eprintln!("Cortez needs an interactive terminal. Try 'cortez status'.");
        return EX_UNAVAILABLE.into();
    }
    match launch() {
        Ok(code) => code,
        Err(error) => {
            eprintln!("Cannot start the Cortez interface: {error}");
            EX_UNAVAILABLE.into()
        }
    }
}

fn launch() -> io::Result<ExitCode> {
    // Resolve uv's launcher symlink, but keep the interpreter inside its venv.
    let launcher = env::current_exe()?.canonicalize()?;
    let interpreter = format!("python{}", env::consts::EXE_SUFFIX);
    let mut python = Command::new(launcher.with_file_name(interpreter));
    python.args(["-I", "-m", "cortez_tui"]);

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        Err(python.exec())
    }
    #[cfg(windows)]
    {
        let result = python.status()?;
        std::process::exit(result.code().unwrap_or(1))
    }
}
