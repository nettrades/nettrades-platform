// The source of tunnel.dll (Dockerfile): one released version of WireGuard for
// Windows. go.sum has the checksums, so nothing else is ever compiled.
module nettrades.ai/wireguard-dll

go 1.26

tool golang.zx2c4.com/wireguard/windows/embeddable-dll-service

require (
	golang.org/x/crypto v0.50.0 // indirect
	golang.org/x/sys v0.43.0 // indirect
	golang.org/x/text v0.36.0 // indirect
	golang.zx2c4.com/wireguard/windows v1.1.1 // indirect
)
