// =============================================================================
// FILE: nettrades-node/internal/sandbox/restricted_windows.go
// PURPOSE:
//   The Windows half of the engine sandbox (#245). No administrator is needed.
//
//   The engine gets a "restricted token": an identity that Windows checks twice
//   for everything it opens. The first check is as for the person. The second
//   counts only a short list: what every user of the computer may open (Windows
//   and its drivers, installed programs), and the files and folders that the
//   policy names. The person's own files belong to them alone, so they fail the
//   second check.
//
//   Each path of a policy gets a name of its own, a SID made from the path
//   (sidOf). That name is allowed in the path's access list, and is in the list
//   of the second check only for a program whose policy has the path. So the code
//   of a model can't read the models folder, although the engine can. The entry
//   in the access list stays, and gives nothing to anybody else.
//
//   The token also has the integrity level "low": Windows refuses to let it write
//   anywhere but in the folders that the policy lets it write in, and it has no
//   privileges. Programs that it starts have the same token.
//
//   What this can't do: limit the network. That needs an administrator. So the
//   level is "partial", as on a Linux with files only.
//
//   One folder the engine may write in: engineCache. NVIDIA's driver builds small
//   programs for the card when a model is loaded, and keeps them for the next
//   time in a folder of the person, which the engine can't open. Without a place
//   of its own every load took six seconds longer (measured). The person's folder
//   isn't opened for it, because their other programs load from there.
//
//   The program is started with the token itself. There is no sandbox-exec in
//   between as on Linux and macOS, and the process ID is the engine's.
// SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
// Copyright (c) 2026 NETTRADES LIMITED (UK Company No. 08160657). All rights reserved.
// =============================================================================

package sandbox

import (
	"context"
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"syscall"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	mayRead  = windows.FILE_GENERIC_READ | windows.FILE_GENERIC_EXECUTE
	mayWrite = mayRead | windows.FILE_GENERIC_WRITE | windows.DELETE
	// DISABLE_MAX_PRIVILEGE: no privilege but the one to pass through folders.
	noPrivileges = 0x1
)

// x/sys/windows doesn't have this one.
var createRestrictedToken = windows.NewLazySystemDLL("advapi32.dll").NewProc("CreateRestrictedToken")

// ABI is 0: there is no Landlock here.
func ABI() int { return 0 }

// Detect tries it: a program of Windows must read a file in the folder that its
// policy names, and be refused one in the folder beside it. Only then is the engine called confined.
func Detect(enabled bool) Level {
	if !enabled {
		return LevelOff
	}
	if err := try(); err != nil {
		return LevelUnavailable
	}
	return LevelPartial
}

func try() error {
	dir, err := os.MkdirTemp("", "nettrades-sandbox-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(dir)
	system, err := windows.GetSystemDirectory()
	if err != nil {
		return err
	}
	finds := func(file string, p Policy) error {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		// It ends with 0 when the word is in the file.
		cmd := exec.CommandContext(ctx, filepath.Join(system, "findstr.exe"), "nettrades", file)
		cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: windows.CREATE_NO_WINDOW}
		Wrap(cmd, "", p)
		return cmd.Run()
	}
	named, other := filepath.Join(dir, "named"), filepath.Join(dir, "other")
	for _, d := range []string{named, other} {
		if err := errors.Join(os.Mkdir(d, 0o700), os.WriteFile(filepath.Join(d, "file"), []byte("nettrades\r\n"), 0o600)); err != nil {
			return err
		}
	}
	p := Policy{Read: []string{named}}
	if err := finds(filepath.Join(named, "file"), p); err != nil {
		return fmt.Errorf("a program doesn't run with fewer rights: %w", err)
	}
	if finds(filepath.Join(other, "file"), p) == nil {
		return errors.New("a program with fewer rights reads any file")
	}
	return nil
}

// Main refuses: on Windows Wrap does it all.
func Main([]string) error { return errors.New("sandbox-exec: only available on Linux and macOS") }

// engineCache is where the driver of the card keeps what it has built, beside the
// run folder: that one is empty after the NODE has ended, and this has to stay.
// Only the engine reads it again. Deleting it costs some seconds once.
const engineCache = "card-cache"

// EnginePolicy is what llama-server may open beside what every user of the
// computer may: its own folder, the models folder and its run folder, and to
// write in, the cache folder.
func EnginePolicy(serverBin, modelsDir, runDir string) Policy {
	p := Policy{Read: []string{filepath.Dir(serverBin), modelsDir, runDir}, Exec: []string{serverBin}}
	// The driver doesn't make the folder itself. Without it the engine works,
	// and only loads more slowly.
	cache := filepath.Join(filepath.Dir(runDir), engineCache)
	if os.MkdirAll(cache, 0o700) == nil {
		p.Write = []string{cache}
		p.Env = []string{"__GL_SHADER_DISK_CACHE=1", "__GL_SHADER_DISK_CACHE_PATH=" + cache}
	}
	return p
}

// AlonePolicy is for a program that gets what it works on from the NODE.
func AlonePolicy() Policy { return Policy{} }

// Wrap makes cmd start with a token that has only the rights of p. When that
// isn't possible, cmd doesn't start and says why: it never runs without.
func Wrap(cmd *exec.Cmd, _ string, p Policy) {
	token, err := tokenFor(cmd.Path, p)
	if err != nil {
		cmd.Err = errors.Join(cmd.Err, fmt.Errorf("the program was not started, because its rights can't be reduced: %w", err))
		return
	}
	if cmd.SysProcAttr == nil {
		cmd.SysProcAttr = &syscall.SysProcAttr{}
	}
	cmd.SysProcAttr.Token = syscall.Token(token)
	// With a token, Go would give it the environment of a new sign-in instead of
	// this program's.
	if cmd.Env == nil {
		cmd.Env = os.Environ()
	}
	cmd.Env = append(slices.Clip(cmd.Env), p.Env...) // the list may be shared
	runtime.AddCleanup(cmd, func(t windows.Token) { t.Close() }, token)
}

// tokenFor lets p's paths be opened by their names, and makes a token with them.
func tokenFor(program string, p Policy) (windows.Token, error) {
	own, err := allow(program, mayRead)
	if err != nil {
		return 0, err
	}
	names := []*windows.SID{own}
	for _, x := range []struct {
		paths []string
		mask  windows.ACCESS_MASK
	}{{p.Read, mayRead}, {p.Exec, mayRead}, {p.Write, mayWrite}} {
		for _, path := range x.paths {
			if _, err := os.Stat(path); errors.Is(err, os.ErrNotExist) {
				continue // as on Linux
			}
			sid, err := allow(path, x.mask)
			if err != nil {
				return 0, err
			}
			names = append(names, sid)
		}
	}
	return restricted(own, names)
}

// sidOf is the name of a path in access lists. S-1-5-80 is the range that Windows
// makes from the names of services in the same way, so it asks no domain who this
// is.
func sidOf(path string) (*windows.SID, error) {
	sum := sha256.Sum256([]byte("nettrades:" + strings.ToLower(filepath.Clean(path))))
	var b strings.Builder
	b.WriteString("S-1-5-80")
	for i := range 5 {
		fmt.Fprintf(&b, "-%d", binary.LittleEndian.Uint32(sum[4*i:]))
	}
	return windows.StringToSid(b.String())
}

// lists: reading an access list and writing it with one more entry is one step.
var lists sync.Mutex

// allow lets the name of path open it and, for a folder, all that is in it or is
// made in it. A file that was moved into the folder has the access list of the
// place where it was, so every start looks through the folder for those.
func allow(path string, mask windows.ACCESS_MASK) (*windows.SID, error) {
	sid, err := sidOf(path)
	if err != nil {
		return nil, err
	}
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	lists.Lock()
	defer lists.Unlock()
	if err := add(path, sid, mask, info.IsDir()); err != nil || !info.IsDir() {
		return sid, err
	}
	return sid, filepath.WalkDir(path, func(file string, d fs.DirEntry, err error) error {
		if err != nil || !d.Type().IsRegular() {
			return nil // what the person can't look into, the engine can't either
		}
		sd, err := windows.GetNamedSecurityInfo(file, windows.SE_FILE_OBJECT, windows.DACL_SECURITY_INFORMATION)
		if err != nil || strings.Contains(sd.String(), sid.String()) {
			return nil
		}
		return add(file, sid, mask, false)
	})
}

// add puts sid into the access list of one file or folder.
func add(path string, sid *windows.SID, mask windows.ACCESS_MASK, folder bool) error {
	sd, err := windows.GetNamedSecurityInfo(path, windows.SE_FILE_OBJECT, windows.DACL_SECURITY_INFORMATION)
	if err != nil {
		return fmt.Errorf("%s: %w", path, err)
	}
	before, _, err := sd.DACL()
	if err != nil || before == nil {
		// Without a list everybody may open it: a disk without rights (FAT). A
		// list with one entry would shut the person out.
		return nil
	}
	entry := windows.EXPLICIT_ACCESS{
		AccessPermissions: mask, AccessMode: windows.GRANT_ACCESS, Inheritance: windows.NO_INHERITANCE,
		Trustee: windows.TRUSTEE{TrusteeForm: windows.TRUSTEE_IS_SID, TrusteeType: windows.TRUSTEE_IS_UNKNOWN, TrusteeValue: windows.TrusteeValueFromSID(sid)},
	}
	if folder {
		entry.Inheritance = windows.SUB_CONTAINERS_AND_OBJECTS_INHERIT
	}
	after, err := windows.ACLFromEntries([]windows.EXPLICIT_ACCESS{entry}, before)
	if err != nil {
		return fmt.Errorf("%s: %w", path, err)
	}
	err = windows.SetNamedSecurityInfo(path, windows.SE_FILE_OBJECT, windows.DACL_SECURITY_INFORMATION, nil, nil, after, nil)
	runtime.KeepAlive(sd) // before points into it
	if errors.Is(err, windows.ERROR_ACCESS_DENIED) && mask == mayRead {
		// Installed for all users, by an administrator. Then every user may read
		// it, and so may the engine. If not, the engine says what it can't open.
		return nil
	}
	if err == nil && mask == mayWrite {
		err = low(path, folder)
	}
	if err != nil {
		return fmt.Errorf("%s: %w", path, err)
	}
	return nil
}

// low lets programs of low integrity write a file, or in a folder.
func low(path string, folder bool) error {
	label := "S:(ML;;NW;;;LW)"
	if folder {
		label = "S:(ML;OICI;NW;;;LW)"
	}
	sd, err := windows.SecurityDescriptorFromString(label)
	if err != nil {
		return err
	}
	sacl, _, err := sd.SACL()
	if err != nil {
		return err
	}
	err = windows.SetNamedSecurityInfo(path, windows.SE_FILE_OBJECT, windows.LABEL_SECURITY_INFORMATION, nil, nil, nil, sacl)
	runtime.KeepAlive(sd)
	return err
}

// restricted makes the token of this program into one whose second check counts
// only names and what is for every user.
func restricted(own *windows.SID, names []*windows.SID) (windows.Token, error) {
	var mine windows.Token
	if err := windows.OpenProcessToken(windows.CurrentProcess(), windows.TOKEN_DUPLICATE|windows.TOKEN_QUERY|windows.TOKEN_ASSIGN_PRIMARY|windows.TOKEN_ADJUST_DEFAULT, &mine); err != nil {
		return 0, err
	}
	defer mine.Close()
	for _, kind := range []windows.WELL_KNOWN_SID_TYPE{windows.WinWorldSid, windows.WinBuiltinUsersSid} {
		sid, err := windows.CreateWellKnownSid(kind)
		if err != nil {
			return 0, err
		}
		names = append(names, sid)
	}
	// The sign-in of the person: the screen and what programs of one sign-in
	// share. A service has none.
	groups, err := mine.GetTokenGroups()
	if err != nil {
		return 0, err
	}
	for _, g := range groups.AllGroups() {
		if g.Attributes&windows.SE_GROUP_LOGON_ID == windows.SE_GROUP_LOGON_ID {
			names = append(names, g.Sid)
		}
	}
	list := make([]windows.SIDAndAttributes, len(names))
	for i, sid := range names {
		list[i].Sid = sid
	}
	var token windows.Token
	ok, _, err := createRestrictedToken.Call(uintptr(mine), noPrivileges, 0, 0, 0, 0, uintptr(len(list)), uintptr(unsafe.Pointer(&list[0])), uintptr(unsafe.Pointer(&token)))
	runtime.KeepAlive(names)
	runtime.KeepAlive(groups)
	if ok == 0 {
		return 0, fmt.Errorf("CreateRestrictedToken: %w", err)
	}
	if err := errors.Join(itsOwnObjects(token, own), lowIntegrity(token)); err != nil {
		token.Close()
		return 0, err
	}
	return token, nil
}

// itsOwnObjects lets the program open what it makes itself: threads, events,
// pipes. They would belong to the person, and fail the second check.
func itsOwnObjects(token windows.Token, own *windows.SID) error {
	user, err := token.GetTokenUser()
	if err != nil {
		return err
	}
	sd, err := windows.SecurityDescriptorFromString(fmt.Sprintf("D:(A;;GA;;;SY)(A;;GA;;;%s)(A;;GA;;;%s)", user.User.Sid, own))
	if err != nil {
		return err
	}
	acl, _, err := sd.DACL()
	if err != nil {
		return err
	}
	err = windows.SetTokenInformation(token, windows.TokenDefaultDacl, (*byte)(unsafe.Pointer(&acl)), uint32(unsafe.Sizeof(acl)))
	runtime.KeepAlive(sd)
	return err
}

func lowIntegrity(token windows.Token) error {
	sid, err := windows.CreateWellKnownSid(windows.WinLowLabelSid)
	if err != nil {
		return err
	}
	label := windows.Tokenmandatorylabel{Label: windows.SIDAndAttributes{Sid: sid, Attributes: windows.SE_GROUP_INTEGRITY}}
	err = windows.SetTokenInformation(token, windows.TokenIntegrityLevel, (*byte)(unsafe.Pointer(&label)), label.Size())
	runtime.KeepAlive(sid)
	return err
}
