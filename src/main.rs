//! Entry point for the Cortez executable.
//!
//! Follow [`main`] from argument parsing to the last `match`. A subcommand
//! runs entirely in Rust. With no subcommand, [`tui`] starts the Python UI.

use clap::{Parser, Subcommand};
use std::env;
use std::io::{self, ErrorKind, IsTerminal};
use std::path::Path;
use std::process::{Command, ExitCode};

// This declaration brings src/profiles.rs into the same crate as a module.
mod profiles;

/// The command line after parsing. Clap derives the parser from this type.
#[derive(Parser)]
#[command(
    version,
    about = "Open the terminal interface or manage local participants"
)]
struct Cli {
    #[command(subcommand)]
    command: Option<Commands>,
}

/// Each variant represents a command and carries just the data it needs.
#[derive(Subcommand)]
enum Commands {
    /// Check access to ~/.cortez without creating or changing it
    Status,

    // Flattening puts both creation commands beside `status` in the CLI.
    // The Rust value still nests the chosen request inside `Create`.
    #[command(flatten)]
    Create(profiles::Create),
}

// Reserve 1 for the ordinary negative answer. Use sysexits values for errors.
const EX_USAGE: u8 = 64;
const EX_UNAVAILABLE: u8 = 69;
const EX_IOERR: u8 = 74;
const EX_TEMPFAIL: u8 = 75;
const EX_NOPERM: u8 = 77;
const EX_CONFIG: u8 = 78;

/// Parse once, dispatch the request and return its exit status to the shell.
///
/// `try_parse` gives us a `Result` so we can choose our own exit codes.
/// Clap also uses the `Err` path to request help and version output. In
/// those cases printing the message successfully is the whole job.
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

    // A `let ... else` must leave this path if the pattern fails. From the
    // next statement onwards, `command` is a Commands value, unwrapped.
    let Some(command) = cli.command else {
        return tui();
    };
    let Some(home) = env::home_dir().filter(|home| home.is_absolute()) else {
        eprintln!("Cannot determine the home directory.");
        return EX_CONFIG.into();
    };

    // `join` gives us an owned PathBuf. Both arms borrow it as a &Path.
    // The match is the final expression, so its value becomes main's result.
    let directory = home.join(".cortez");
    match command {
        Commands::Status => status(&directory),
        Commands::Create(request) => profiles::create(&directory, request),
    }
}

/// Report whether the local directory exists and is usable without changing it.
///
/// The guard on the first `Err` arm picks out a missing directory. That is
/// an ordinary negative answer (exit 1). Other errors need a diagnostic.
fn status(directory: &Path) -> ExitCode {
    match check_directory(directory) {
        Ok(()) => {
            println!("Cortez is initialised.");
            ExitCode::SUCCESS
        }
        Err(error) if error.kind() == ErrorKind::NotFound => {
            println!("Cortez is not initialised.");
            ExitCode::FAILURE
        }
        Err(error) => directory_error(error),
    }
}

/// Report a filesystem error and translate its kind into a process exit code.
///
/// Each match arm produces a `u8`. The return type tells Rust which type
/// to convert that number into when it sees the final `.into()`.
fn directory_error(error: io::Error) -> ExitCode {
    eprintln!("Cannot use .cortez: {error}");
    match error.kind() {
        ErrorKind::NotADirectory => EX_CONFIG,
        ErrorKind::PermissionDenied | ErrorKind::ReadOnlyFilesystem => EX_NOPERM,
        _ => EX_IOERR,
    }
    .into()
}

/// Check that a path names a directory we can list, traverse and write to.
///
/// A `&Path` borrows a path for this call. The caller can lend us a
/// `&PathBuf` through Rust's deref coercion and keep using it afterwards.
///
/// `io::Result<()>` is shorthand for `Result<(), io::Error>`. Success has
/// no payload beyond the unit value `()`. On failure, `?` returns early
/// with the error, converting its type if necessary. The caller decides
/// what a missing directory means for this particular command.
fn check_directory(path: &Path) -> io::Result<()> {
    if !path.metadata()?.is_dir() {
        return Err(ErrorKind::NotADirectory.into());
    }
    // `cfg` selects code at compile time. Each target can import its own
    // OS interfaces inside the block that uses them.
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

/// Require an interactive terminal at both ends before starting Textual.
///
/// This is the boundary between the I/O errors returned by [`launch`]
/// and the diagnostic and exit status seen by someone running Cortez.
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

/// Run `cortez_tui` with the Python interpreter beside the installed launcher.
///
/// On Unix a successful `exec` replaces this process. It can return here
/// only on failure, which explains the apparently unconditional `Err`.
/// On Windows we wait for the child and pass its exit code to the OS.
/// `process::exit` never returns, so that branch needs no `Ok` value either.
fn launch() -> io::Result<ExitCode> {
    // Resolve uv's launcher symlink, but keep the interpreter inside its venv.
    let launcher = env::current_exe()?.canonicalize()?;
    let interpreter = format!("python{}", env::consts::EXE_SUFFIX);
    let mut python = Command::new(launcher.with_file_name(interpreter));
    // `-I` isolates Python from the caller's import path, and `-m` runs
    // the installed package's __main__.py.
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
