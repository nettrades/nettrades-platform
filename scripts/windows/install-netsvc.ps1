# =============================================================================
# FILE: scripts/windows/install-netsvc.ps1
# PURPOSE: Register (or update) the NETTRADES Node service (issue #70).
#
# UPDATE (issue #70): nettrades-netsvc.exe is now the native Node daemon. Its
# `install` command copies the bundle to %ProgramFiles%\NETTRADES\Node, locks
# C:\ProgramData\NETTRADES\node, writes a fresh API token readable by
# -GrantUser, and creates or updates the service in place (idempotent).
# This script additionally removes the portproxy and firewall rules the old
# WSL port-forwarding service left behind (migration only: the daemon itself
# contains no netsh logic any more).
#
# HISTORY (the original purpose, kept for context):
# Part of the code for the NETTRADES Networking Service, a Go-based Windows service using the official 
# Go extended standard library golang.org/x/sys/windows/svc for NETTRADES WSL Port Forwarding
# Launcher's NSIS installer registers the service during installation. The deployment scripts call 
# phase-windows-service.sh

# The problem it solves:
# WSL2 is running in NAT mode. The WSL distro has a different IP address on a private virtual 
# subnet that only the Windows host can route to. The Windows host's vEthernet (WSL) adapter 
# is the only thing that can reach WSL. Other machines cannot reach it — that is why ping works. 
# (Other machines can reach the Windows host via ICMP at the Ethernet layer, but the TCP 
# connection to WSL from the other machines is impossible.
# Also after WSL restarts (e.g., after wsl --shutdown) it changes the WSL IP

# Windows 10 does not support mirrored networking
# networkingMode=mirrored — the single-line fix that makes WSL2 share the Windows 
# host's IP — is only available on Windows 11 22H2 and later. 
# It does not exist on Windows 10.  On Windows 10, WSL2 is locked into NAT mode.
# =============================================================================

param(
    [string]$ServiceExe = "$PSScriptRoot\nettrades-netsvc.exe",
    [string]$ServiceName = "NETTRADESNetSvc",
    # The interactive user whose Launcher must read the service API token,
    # e.g. "ACME\ada". Defaults to the user who launched this script.
    [string]$GrantUser = "$env:USERDOMAIN\$env:USERNAME"
)

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Error "Must run as Administrator."
    exit 1
}

if ($GrantUser -notmatch '^[A-Za-z0-9._ -]{1,64}(\\[A-Za-z0-9._ -]{1,64})?$') {
    Write-Error "GrantUser must look like DOMAIN\user."
    exit 1
}

# --- Migration: remove what the old WSL port-forwarding service created. ---
# Only rules for its ports (8069, 8000, 3002) that forward into a WSL NAT
# address (172.16.0.0/12) are removed, so unrelated portproxy rules survive.
$legacyPorts = @('8069', '8000', '3002')
$lines = netsh interface portproxy show v4tov4 2>$null
foreach ($line in $lines) {
    $f = ($line -split '\s+') | Where-Object { $_ -ne '' }
    if ($f.Count -ge 4 -and $legacyPorts -contains $f[1] -and $f[2] -match '^172\.(1[6-9]|2[0-9]|3[01])\.') {
        netsh interface portproxy delete v4tov4 listenport=$($f[1]) listenaddress=$($f[0]) | Out-Null
        Write-Host "Removed legacy WSL port forwarding $($f[0]):$($f[1]) -> $($f[2])"
    }
}
Get-NetFirewallRule -DisplayName 'NETTRADES WSL Bridge *' -ErrorAction SilentlyContinue |
    Remove-NetFirewallRule -ErrorAction SilentlyContinue

# --- Install or update the service (idempotent; stops it first). ---
& $ServiceExe install --grant-user $GrantUser
if ($LASTEXITCODE -ne 0) {
    Write-Error "Service installation failed."
    exit 1
}

Write-Host "NETTRADES Node service ($ServiceName) installed and started."
