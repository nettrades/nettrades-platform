//go:build windows

package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"golang.org/x/sys/windows"

	"github.com/nettrades/nettrades-platform/nettrades-netsvc/internal/secrets"
)

// refuseReparse refuses a path that is a symlink or junction (a junction
// planted at C:\ProgramData\NETTRADES would redirect the token elsewhere).
func refuseReparse(path string) error {
	fi, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	if fi.Mode()&(os.ModeSymlink|os.ModeIrregular) != 0 {
		return fmt.Errorf("%s is a link or junction; refusing", path)
	}
	return nil
}

// applySDDL sets owner and protected DACL on path from an SDDL string.
func applySDDL(path, sddl string) error {
	sd, err := windows.SecurityDescriptorFromString(sddl)
	if err != nil {
		return fmt.Errorf("parse SDDL: %w", err)
	}
	owner, _, err := sd.Owner()
	if err != nil {
		return err
	}
	dacl, _, err := sd.DACL()
	if err != nil {
		return err
	}
	return windows.SetNamedSecurityInfo(path, windows.SE_FILE_OBJECT,
		windows.OWNER_SECURITY_INFORMATION|windows.DACL_SECURITY_INFORMATION|windows.PROTECTED_DACL_SECURITY_INFORMATION,
		owner, nil, dacl, nil)
}

func sddlOf(path string) (string, error) {
	sd, err := windows.GetNamedSecurityInfo(path, windows.SE_FILE_OBJECT,
		windows.OWNER_SECURITY_INFORMATION|windows.DACL_SECURITY_INFORMATION)
	if err != nil {
		return "", err
	}
	return sd.String(), nil
}

// prepareServiceToken locks dataDir, then writes a fresh token to tokenFile.
// Order matters: the DACL is protected before any secret exists, and the
// token is always regenerated, so a file planted beforehand is never used.
func prepareServiceToken(dataDir, tokenFile, grantUser string) error {
	parent := filepath.Dir(dataDir)
	for _, p := range []string{parent, dataDir} {
		if err := refuseReparse(p); err != nil {
			return err
		}
	}
	var userSID string
	if grantUser != "" {
		sid, _, _, err := windows.LookupSID("", grantUser)
		if err != nil {
			return fmt.Errorf("unknown user %q: %w", grantUser, err)
		}
		userSID = sid.String()
	}
	nodeSDDL, err := nodeDirSDDL(userSID)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dataDir, 0o700); err != nil {
		return err
	}
	if err := applySDDL(parent, parentDirSDDL); err != nil {
		return fmt.Errorf("lock %s: %w", parent, err)
	}
	if err := applySDDL(dataDir, nodeSDDL); err != nil {
		return fmt.Errorf("lock %s: %w", dataDir, err)
	}
	if got, err := sddlOf(dataDir); err != nil || daclTooOpen(got) {
		return fmt.Errorf("verify %s ACL failed: %q %v", dataDir, got, err)
	}
	// Never trust an existing token file: replace it.
	if err := os.Remove(tokenFile); err != nil && !os.IsNotExist(err) {
		return err
	}
	tok, err := secrets.NewToken()
	if err != nil {
		return err
	}
	if err := (secrets.FileStore{Path: tokenFile}).Set(tok); err != nil {
		return err
	}
	// The file inherits the directory DACL; set it explicitly as well.
	if err := applySDDL(tokenFile, nodeSDDL); err != nil {
		return err
	}
	got, err := sddlOf(tokenFile)
	if err != nil || daclTooOpen(got) {
		return fmt.Errorf("verify token ACL failed: %q %v", got, err)
	}
	fmt.Printf("Token file %s ACL: %s\n", tokenFile, got)
	return nil
}

// checkTokenFile runs at service start: the token file must be owned by
// SYSTEM or Administrators and must not be readable by broad groups.
func checkTokenFile(path string) error {
	if err := refuseReparse(path); err != nil {
		return err
	}
	sd, err := windows.GetNamedSecurityInfo(path, windows.SE_FILE_OBJECT,
		windows.OWNER_SECURITY_INFORMATION|windows.DACL_SECURITY_INFORMATION)
	if os.IsNotExist(err) || errors.Is(err, windows.ERROR_FILE_NOT_FOUND) {
		return nil // LoadOrCreate will create it inside the locked directory
	}
	if err != nil {
		return err
	}
	owner, _, err := sd.Owner()
	if err != nil {
		return err
	}
	if !owner.IsWellKnown(windows.WinLocalSystemSid) && !owner.IsWellKnown(windows.WinBuiltinAdministratorsSid) {
		return fmt.Errorf("token file %s is owned by %s, not SYSTEM/Administrators; reinstall the service", path, owner)
	}
	if daclTooOpen(sd.String()) {
		return fmt.Errorf("token file %s is readable by ordinary users; reinstall the service", path)
	}
	return nil
}
