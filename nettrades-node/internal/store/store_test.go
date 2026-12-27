package store

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"testing"
	"testing/fstest"
)

var ctx = context.Background()

func opened(t *testing.T, path string) *DB {
	t.Helper()
	db, err := Open(ctx, path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Close() })
	return db
}

func TestTheSettingsCount(t *testing.T) {
	db := opened(t, filepath.Join(t.TempDir(), "node.db"))
	for name, want := range map[string]string{
		"journal_mode": "wal", "synchronous": "1", "locking_mode": "exclusive", "busy_timeout": "5000",
		"secure_delete": "1", "foreign_keys": "1", "auto_vacuum": "1", "temp_store": "2",
	} {
		var got string
		if err := db.QueryRow("PRAGMA " + name).Scan(&got); err != nil || got != want {
			t.Errorf("%s = %q (%v), want %q", name, got, err, want)
		}
	}
}

func TestAnyFolderName(t *testing.T) {
	path := filepath.Join(t.TempDir(), "Ünï code #1 100% a+b", "node.db")
	opened(t, path)
	fi, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if runtime.GOOS != "windows" {
		if fi.Mode().Perm() != 0o600 {
			t.Errorf("mode %v, want 0600", fi.Mode().Perm())
		}
		if log, err := os.Stat(path + "-wal"); err == nil && log.Mode().Perm() != 0o600 {
			t.Errorf("mode of the log %v, want 0600", log.Mode().Perm())
		}
	}
}

// A second program: this test binary again, which only opens the file.
func TestOneProgramAtATime(t *testing.T) {
	if path := os.Getenv("STORE_TEST_OPEN"); path != "" {
		db, err := Open(ctx, path)
		if errors.Is(err, ErrInUse) {
			os.Exit(7)
		}
		if err != nil {
			t.Fatal(err)
		}
		db.Close()
		return
	}
	path := filepath.Join(t.TempDir(), "node.db")
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	second := func() error {
		cmd := exec.Command(self, "-test.run=^TestOneProgramAtATime$")
		cmd.Env = append(os.Environ(), "STORE_TEST_OPEN="+path)
		return cmd.Run()
	}
	for range 2 { // the first time it makes the tables, then it finds them
		db, err := Open(ctx, path)
		if err != nil {
			t.Fatal(err)
		}
		var exit *exec.ExitError
		if err := second(); !errors.As(err, &exit) || exit.ExitCode() != 7 {
			t.Fatalf("a second program: %v, want ErrInUse", err)
		}
		if err := db.Close(); err != nil {
			t.Fatal(err)
		}
		if err := second(); err != nil {
			t.Fatalf("after the first has ended: %v", err)
		}
	}
}

func version(t *testing.T, db *sql.DB) (n int) {
	t.Helper()
	if err := db.QueryRow("PRAGMA user_version").Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func TestMigrations(t *testing.T) {
	path := filepath.Join(t.TempDir(), "node.db")
	files := fstest.MapFS{"0001_a.sql": {Data: []byte("CREATE TABLE a (x INTEGER); INSERT INTO a VALUES (1)")}}
	at := func(want int) {
		t.Helper()
		db, err := open(ctx, path, files)
		if err != nil {
			t.Fatal(err)
		}
		defer db.Close()
		var n int
		if err := db.QueryRow("SELECT count(*) FROM a").Scan(&n); err != nil || n != 1 || version(t, db.DB) != want {
			t.Fatalf("%d rows (%v), version %d, want 1 and %d", n, err, version(t, db.DB), want)
		}
	}
	at(1)
	at(1) // nothing runs twice

	// One that fails leaves the version before, and nothing of itself.
	files["0002_b.sql"] = &fstest.MapFile{Data: []byte("CREATE TABLE b (x INTEGER); INSERT INTO missing VALUES (1)")}
	if _, err := open(ctx, path, files); err == nil {
		t.Fatal("a migration that fails must be an error")
	}
	good := files["0002_b.sql"]
	delete(files, "0002_b.sql")
	at(1)
	good.Data = []byte("CREATE TABLE b (x INTEGER)") // fails if b were there
	files["0002_b.sql"] = good
	at(2)

	// The program of the version before works with the newer file.
	delete(files, "0002_b.sql")
	at(2)

	files["0003_c.sql"] = &fstest.MapFile{Data: []byte("SELECT 1")}
	if _, err := open(ctx, path, files); err == nil {
		t.Fatal("a missing number must be an error")
	}
}

// The program is stopped in the middle of a migration: only the files as they
// are then remain.
func TestAStopInTheMiddleOfAMigration(t *testing.T) {
	path := filepath.Join(t.TempDir(), "node.db")
	db := opened(t, path)
	err := db.Do(ctx, func(tx *sql.Tx) error {
		if _, err := tx.Exec("CREATE TABLE half (x INTEGER); PRAGMA user_version = 99"); err != nil {
			return err
		}
		return copyFiles(path, path+".stopped")
	})
	if err != nil {
		t.Fatal(err)
	}
	after := opened(t, path+".stopped")
	var n int
	if err := after.QueryRow("SELECT count(*) FROM sqlite_schema WHERE name = 'half'").Scan(&n); err != nil || n != 0 {
		t.Fatalf("half a migration is there (%v)", err)
	}
	if v := version(t, after.DB); v == 99 {
		t.Fatal("the version of a migration that didn't end")
	}
}

func copyFiles(from, to string) error {
	for _, end := range []string{"", "-wal"} {
		b, err := os.ReadFile(from + end)
		if err != nil {
			return err
		}
		if err := os.WriteFile(to+end, b, 0o600); err != nil {
			return err
		}
	}
	return nil
}

func TestWhatIsDeletedIsInNoFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "node.db")
	db := opened(t, path)
	words := []byte("words that nobody should find")
	there := func() (n int) {
		for _, end := range []string{"", "-wal"} {
			b, err := os.ReadFile(path + end)
			if err != nil && !errors.Is(err, os.ErrNotExist) {
				t.Fatal(err)
			}
			n += bytes.Count(b, words)
		}
		return n
	}
	for _, sql := range []string{"INSERT INTO note (name, value) VALUES ('a', '" + string(words) + "')", "DELETE FROM note"} {
		if _, err := db.Exec(sql); err != nil {
			t.Fatal(err)
		}
		if there() == 0 {
			t.Fatal("the log should have the words until it is emptied")
		}
	}
	if err := db.Settle(ctx); err != nil {
		t.Fatal(err)
	}
	if n := there(); n != 0 {
		t.Fatalf("the words are still there, %d times", n)
	}
}

func TestADamagedFileIsAnError(t *testing.T) {
	path := filepath.Join(t.TempDir(), "node.db")
	if err := os.WriteFile(path, bytes.Repeat([]byte("not a database "), 400), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Open(ctx, path); err == nil || errors.Is(err, ErrInUse) {
		t.Fatalf("Open = %v, want an error about the file", err)
	}
	if b, _ := os.ReadFile(path); !bytes.HasPrefix(b, []byte("not a database")) {
		t.Fatal("the file must stay as it is")
	}
}
