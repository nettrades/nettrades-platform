package secrets

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

// CmdRunner runs a command with optional stdin. Injected so tests do not
// touch a real keychain. Arguments are always an array; there is no shell.
type CmdRunner func(ctx context.Context, stdin string, name string, args ...string) (stdout []byte, err error)

func execRun(ctx context.Context, stdin string, name string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	c := exec.CommandContext(ctx, name, args...)
	if stdin != "" {
		c.Stdin = strings.NewReader(stdin)
	}
	var out bytes.Buffer
	c.Stdout = &out
	err := c.Run()
	return out.Bytes(), err
}

func checked(out []byte) (string, error) {
	t := strings.TrimSpace(string(out))
	if t == "" {
		return "", ErrNotFound
	}
	if !ValidToken(t) {
		return "", ErrCorrupt
	}
	return t, nil
}

// MacKeychain uses /usr/bin/security. `security add-generic-password` has no
// stdin mode, so the token is briefly in the argv of a short-lived process
// owned by the same user; macOS hides other users' argv from non-root.
type MacKeychain struct {
	Run CmdRunner
	Of  string // the account of the entry, "" for the API token's
}

func (m MacKeychain) Name() string { return "macos-keychain" }

func (m MacKeychain) runner() CmdRunner {
	if m.Run != nil {
		return m.Run
	}
	return execRun
}

func (m MacKeychain) Get() (string, error) {
	out, err := m.runner()(context.Background(), "", "security", "find-generic-password",
		"-s", Service, "-a", account(m.Of), "-w")
	if err != nil {
		return "", ErrNotFound
	}
	return checked(out)
}

func (m MacKeychain) Set(token string) error {
	if !ValidToken(token) {
		return ErrCorrupt
	}
	_, err := m.runner()(context.Background(), "", "security", "add-generic-password", "-U",
		"-s", Service, "-a", account(m.Of), "-w", token)
	if err != nil {
		return fmt.Errorf("security add-generic-password: %w", err)
	}
	return nil
}

// SecretService uses secret-tool (libsecret), which reads the secret from
// stdin, so the token never appears in argv.
type SecretService struct {
	Run CmdRunner
	Of  string // the account of the entry, "" for the API token's
}

// account is the name of the entry in the keychain.
func account(of string) string {
	if of == "" {
		return Account
	}
	return of
}

func (s SecretService) Name() string { return "secret-service" }

func (s SecretService) runner() CmdRunner {
	if s.Run != nil {
		return s.Run
	}
	return execRun
}

func (s SecretService) Get() (string, error) {
	out, err := s.runner()(context.Background(), "", "secret-tool", "lookup",
		"service", Service, "account", account(s.Of))
	if err != nil {
		var ee *exec.Error
		if errors.As(err, &ee) {
			return "", fmt.Errorf("secret-tool not installed: %w", err)
		}
		return "", ErrNotFound
	}
	return checked(out)
}

func (s SecretService) Set(token string) error {
	if !ValidToken(token) {
		return ErrCorrupt
	}
	label := "NETTRADES Node API token"
	if s.Of != "" {
		label = "NETTRADES Node " + s.Of
	}
	_, err := s.runner()(context.Background(), token, "secret-tool", "store",
		"--label="+label, "service", Service, "account", account(s.Of))
	if err != nil {
		return fmt.Errorf("secret-tool store: %w", err)
	}
	return nil
}
