// The source of tunnel.dll (Dockerfile): one released version of WireGuard for
// Windows. go.sum has the checksums, so nothing else is ever compiled.
module nettrades.ai/wireguard-dll

go 1.26.0

tool golang.zx2c4.com/wireguard/windows/embeddable-dll-service

require (
	golang.org/x/crypto v0.62.0 // indirect
	golang.org/x/sys v0.51.0 // indirect
	golang.org/x/text v0.45.0 // indirect
	golang.zx2c4.com/wireguard/windows v1.1.1 // indirect
)
