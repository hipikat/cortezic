//! Native commands for registering a participant and adding an introduction.
//!
//! [`Create`] describes what the caller asked for. [`create`] handles the
//! terminal and filesystem, leaving the database transaction to [`insert`].
//! The participant owns the ID. A profile can be added later using that ID.

use crate::{EX_IOERR, EX_NOPERM, EX_TEMPFAIL, EX_USAGE, check_directory, directory_error};
use clap::{ArgGroup, Subcommand};
use rusqlite::ffi::{SQLITE_CONSTRAINT_FOREIGNKEY, SQLITE_CONSTRAINT_PRIMARYKEY};
use rusqlite::{Connection, ErrorCode, OpenFlags, TransactionBehavior, params};
use std::fs::{DirBuilder, OpenOptions};
use std::io::{self, ErrorKind};
use std::path::Path;
use std::process::ExitCode;
use std::time::Duration;

/// Embed the same SQL that the Python library reads. `include_str!` resolves
/// this path relative to this source file at compile time. The resulting
/// string lives in the executable, so editing the SQL requires a rebuild.
const SCHEMA: &str = include_str!("../packages/cortez-core/src/cortez/profile.sql");

/// The two requests that [`crate::Commands`] exposes at the top level.
///
/// The variants own their argument strings. In a profile, `Option<String>`
/// distinguishes an omitted field from one the caller supplied. Clap's
/// argument group requires at least one field while allowing several.
#[derive(Subcommand)]
pub enum Create {
    /// Register a participant without a profile and print their ID
    #[command(name = "create-participant")]
    Participant {
        #[arg(long, value_parser = ["human", "agent"])]
        kind: String,
    },

    /// Add a profile to an existing participant and print their ID
    #[command(name = "create-profile", group = ArgGroup::new("fields")
        .args(["name", "address", "pronouns", "introduction"]).required(true).multiple(true))]
    Profile {
        #[arg(long, value_name = "ID", value_parser = nonblank)]
        participant: String,
        /// Display name. Different participants can share a name
        #[arg(long, value_parser = nonblank)]
        name: Option<String>,
        /// Preferred form of address
        #[arg(long, value_parser = nonblank)]
        address: Option<String>,
        /// Pronouns in the participant's own words
        #[arg(long, value_parser = nonblank)]
        pronouns: Option<String>,
        /// A free-form introduction
        #[arg(long, value_parser = nonblank)]
        introduction: Option<String>,
    },
}

/// Check a command-line value before opening the database.
///
/// `text` is borrowed for this call. We trim a view of it for the check
/// and give the request its own copy of the original spelling on success.
/// The error is a string literal. Its `'static` lifetime means the error
/// remains valid even after the caller drops the original input.
fn nonblank(text: &str) -> Result<String, &'static str> {
    if text.trim().is_empty() {
        Err("cannot be blank")
    } else {
        Ok(text.to_owned())
    }
}

/// Run one creation command and print the participant ID after commit.
///
/// The directory is borrowed. We own `request` and can move it into
/// [`insert`] once we know where to write. Only registration may create
/// storage. Trying to introduce an unknown participant in a fresh home
/// should leave that home untouched.
pub fn create(directory: &Path, request: Create) -> ExitCode {
    let path = directory.join("core.sqlite3");
    // `..` ignores all the fields. This pattern inspects the variant
    // without moving any of its strings out of the request.
    if matches!(request, Create::Profile { .. }) {
        match path.try_exists() {
            Ok(true) => {}
            Ok(false) => {
                eprintln!("Unknown participant. No participant database exists.");
                return EX_USAGE.into();
            }
            Err(error) => return directory_error(error),
        }
    } else if let Err(error) = prepare(directory, &path) {
        return directory_error(error);
    }

    match insert(&path, request) {
        Ok(id) => {
            println!("{id}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            // SQLite's extended code distinguishes two reasons a profile
            // can fail. The broader category determines the shell status.
            match error.sqlite_error().map(|e| e.extended_code.get()) {
                Some(SQLITE_CONSTRAINT_FOREIGNKEY) => eprintln!("Unknown participant ID."),
                Some(SQLITE_CONSTRAINT_PRIMARYKEY) => {
                    eprintln!("Participant already has a profile.")
                }
                _ => eprintln!("Cannot save to core.sqlite3: {error}"),
            }
            match error.sqlite_error_code() {
                Some(ErrorCode::DatabaseBusy | ErrorCode::DatabaseLocked) => EX_TEMPFAIL,
                Some(ErrorCode::PermissionDenied | ErrorCode::ReadOnly) => EX_NOPERM,
                Some(ErrorCode::ConstraintViolation) => EX_USAGE,
                _ => EX_IOERR,
            }
            .into()
        }
    }
}

/// Create the directory and empty database file if needed, preserving both
/// the contents and permissions of anything already there.
///
/// On Unix the builders request owner-only access at creation. `create_new`
/// makes the existence check and file creation a single filesystem operation,
/// so another process can safely win the race to create the file.
fn prepare(directory: &Path, path: &Path) -> io::Result<()> {
    let mut dir = DirBuilder::new();
    let mut file = OpenOptions::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
        dir.mode(0o700);
        file.mode(0o600);
    }
    // This let chain binds `error` on failure. The second condition
    // decides whether to propagate it or carry on with the existing path.
    if let Err(error) = dir.create(directory)
        && error.kind() != ErrorKind::AlreadyExists
    {
        return Err(error);
    }
    check_directory(directory)?;
    if let Err(error) = file.write(true).create_new(true).open(path)
        && error.kind() != ErrorKind::AlreadyExists
    {
        return Err(error);
    }
    Ok(())
}

/// Write a participant or a profile and return the participant's owned ID.
///
/// Beginning an immediate transaction reserves the writer before schema
/// setup. The transaction borrows `db` mutably, which is why `db` is `mut`.
/// A failed statement returns early via `?` and dropping the uncommitted
/// transaction rolls it back. On success, `commit` consumes the transaction.
///
/// Each arm of the `match` produces a `String`. Registration reads a new ID
/// from SQLite. Adding a profile moves the existing ID out of the request.
/// The returned `String` belongs to the caller and can outlive the row,
/// the transaction and the connection that produced it.
fn insert(path: &Path, request: Create) -> rusqlite::Result<String> {
    let mut db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE)?;
    db.busy_timeout(Duration::from_secs(1))?;
    // Foreign keys are a per-connection setting. Enable them before BEGIN.
    db.pragma_update(None, "foreign_keys", true)?;
    let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
    let id = match request {
        Create::Participant { kind } => {
            tx.execute_batch(SCHEMA)?;
            // `|row| ...` is a closure. It extracts column zero from the
            // row returned by SQLite, with the type inferred from `id`.
            tx.query_row(
                "INSERT INTO participant (kind) VALUES (?1) RETURNING id",
                [kind],
                |row| row.get(0),
            )?
        }
        Create::Profile {
            // Bind the field named `participant` to the local variable `id`.
            participant: id,
            name,
            address,
            pronouns,
            introduction,
        } => {
            // `params!` borrows the values, so we can still return `id`.
            // The optional fields become SQL NULL when their value is None.
            tx.execute(
                "INSERT INTO profile (participant_id, name, address, pronouns, introduction)
                 VALUES (?1, ?2, ?3, ?4, ?5)",
                params![id, name, address, pronouns, introduction],
            )?;
            id
        }
    };
    tx.commit()?;
    Ok(id)
}
