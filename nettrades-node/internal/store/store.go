// =============================================================================
// FILE: nettrades-node/internal/store/store.go
// PURPOSE:
//
//	The NODE's own database (#9, ADR-025): one SQLite file, node.db, in the
//	daemon's data directory. SQLite is part of this program (a pure Go
//	build), so there is nothing to install.
//
//	- One daemon at a time: the first one locks the file for as long as it
//	  runs, and a second one is told so (ErrInUse).
//	- The tables come from migrations/, in the order of their numbers. Each
//	  runs in one transaction together with its number (PRAGMA
//	  user_version), so after a power cut the file has either the old
//	  tables or the new ones. Migrations only add (ADR-041): an older
//	  version of this program still works with a newer file.
//	- What is deleted is overwritten with zeros (secure_delete), and Settle
//	  empties the log that SQLite writes first, so it is in no file.
//	- Only the account of the daemon can read the file (0600). Secrets are
//	  in the keychain of the operating system, not here (ADR-022).
//
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================
package store

import (
	"context"
	"database/sql"
	"embed"
	"errors"
	"fmt"
	"io/fs"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"modernc.org/sqlite"
	sqlite3 "modernc.org/sqlite/lib"
)

//go:embed migrations/*.sql
var shipped embed.FS

// ErrInUse: another daemon has the database open.
var ErrInUse = errors.New("store: another NETTRADES NODE program uses this database")

// settings of the connection. locking_mode comes before journal_mode: SQLite
// then needs no memory shared between processes.
var settings = []string{
	"busy_timeout(5000)",
	"locking_mode(EXCLUSIVE)",
	"auto_vacuum(FULL)", // the file gets smaller when something is deleted
	"journal_mode(WAL)",
	"synchronous(NORMAL)",
	"secure_delete(ON)",
	"foreign_keys(ON)",
	"temp_store(MEMORY)", // nothing goes into a temporary file
}

// DB is the open database. It has one connection, so its users take turns.
type DB struct{ *sql.DB }

// Open opens the database at path, makes it when there is none, and brings
// its tables up to date.
func Open(ctx context.Context, path string) (*DB, error) {
	migrations, err := fs.Sub(shipped, "migrations")
	if err != nil {
		return nil, err
	}
	return open(ctx, path, migrations)
}

func open(ctx context.Context, path string, migrations fs.FS) (*DB, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return nil, fmt.Errorf("store: %w", err)
	}
	// SQLite gives the log the rights of the file.
	f, err := os.OpenFile(path, os.O_RDWR|os.O_CREATE, 0o600)
	if err != nil {
		return nil, fmt.Errorf("store: %w", err)
	}
	if err := errors.Join(privately(f), f.Close()); err != nil {
		return nil, fmt.Errorf("store: %w", err)
	}
	db, err := sql.Open("sqlite", address(path))
	if err != nil {
		return nil, fmt.Errorf("store: %w", err)
	}
	db.SetMaxOpenConns(1)
	if err := lock(ctx, db); err != nil {
		db.Close()
		return nil, err
	}
	if err := migrate(ctx, db, migrations); err != nil {
		db.Close()
		return nil, err
	}
	d := &DB{db}
	// What a daemon that was stopped in the middle had left in the log.
	if err := d.Settle(ctx); err != nil {
		db.Close()
		return nil, err
	}
	return d, nil
}

// address is path as SQLite's URI, with the settings.
func address(path string) string {
	p := filepath.ToSlash(path)
	if filepath.VolumeName(path) != "" && !strings.HasPrefix(p, "/") {
		p = "/" + p // file:///C:/...
	}
	q := url.Values{"_pragma": settings, "_txlock": {"immediate"}}
	return (&url.URL{Scheme: "file", Path: p, RawQuery: q.Encode()}).String()
}

// lock takes the lock that this connection keeps until it is closed.
func lock(ctx context.Context, db *sql.DB) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		var e *sqlite.Error
		if errors.As(err, &e) && e.Code()&0xff == sqlite3.SQLITE_BUSY {
			return ErrInUse
		}
		return fmt.Errorf("store: %w", err)
	}
	return tx.Commit()
}

// migrate runs the migrations that this file doesn't have yet.
func migrate(ctx context.Context, db *sql.DB, migrations fs.FS) error {
	names, err := fs.Glob(migrations, "*.sql")
	if err != nil {
		return err
	}
	sort.Strings(names)
	var version int
	if err := db.QueryRowContext(ctx, "PRAGMA user_version").Scan(&version); err != nil {
		return fmt.Errorf("store: %w", err)
	}
	for i, name := range names {
		number, err := strconv.Atoi(strings.SplitN(name, "_", 2)[0])
		if err != nil || number != i+1 {
			return fmt.Errorf("store: migration %s should have the number %d", name, i+1)
		}
		if number <= version {
			continue
		}
		text, err := fs.ReadFile(migrations, name)
		if err != nil {
			return err
		}
		err = (&DB{db}).Do(ctx, func(tx *sql.Tx) error {
			if _, err := tx.ExecContext(ctx, string(text)); err != nil {
				return err
			}
			_, err := tx.ExecContext(ctx, fmt.Sprintf("PRAGMA user_version = %d", number))
			return err
		})
		if err != nil {
			return fmt.Errorf("store: migration %s: %w", name, err)
		}
	}
	return nil
}

// Do runs work in one transaction: all of it counts, or nothing.
func (d *DB) Do(ctx context.Context, work func(*sql.Tx) error) error {
	tx, err := d.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback() // does nothing after a commit
	if err := work(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// Settle writes everything into the database file, for good, and empties the
// log. Until then the log still has what was deleted, and a power cut can
// undo the last changes.
func (d *DB) Settle(ctx context.Context) error {
	var busy, pages, moved int
	err := d.QueryRowContext(ctx, "PRAGMA wal_checkpoint(TRUNCATE)").Scan(&busy, &pages, &moved)
	if err != nil {
		return fmt.Errorf("store: emptying the log: %w", err)
	}
	if busy != 0 {
		return errors.New("store: the log could not be emptied")
	}
	return nil
}

// Note reads a value of the table note, "" when there is none.
func Note(ctx context.Context, tx *sql.Tx, name string) (string, error) {
	var value string
	err := tx.QueryRowContext(ctx, "SELECT value FROM note WHERE name = ?", name).Scan(&value)
	if errors.Is(err, sql.ErrNoRows) {
		return "", nil
	}
	return value, err
}

// SetNote writes one; "" removes it.
func SetNote(ctx context.Context, tx *sql.Tx, name, value string) error {
	var err error
	if value == "" {
		_, err = tx.ExecContext(ctx, "DELETE FROM note WHERE name = ?", name)
	} else {
		_, err = tx.ExecContext(ctx, "INSERT INTO note (name, value) VALUES (?, ?)"+
			" ON CONFLICT (name) DO UPDATE SET value = excluded.value", name, value)
	}
	return err
}
