package appkeys

import "runtime"

// isWindows: Windows has no Unix permission bits; the data directory's ACL
// protects the file there.
var isWindows = runtime.GOOS == "windows"
