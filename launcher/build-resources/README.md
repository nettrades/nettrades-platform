# launcher/build-resources

electron-builder's `buildResources` directory (`launcher/package.json`,
`build.directories.buildResources`). Issue #99.

| File | Used for |
|---|---|
| `entitlements.mac.plist` | macOS hardened-runtime entitlements (app and nested executables) |
| `icon.ico` | Windows app, NSIS installer and uninstaller icon (256x256, multi-size) |
| `icon.icns` | macOS app and DMG icon |
| `icon.png` | Linux AppImage/.deb icon (512x512 or 1024x1024) |

The icon files are **not in the repository yet**. electron-builder picks
them up from this folder automatically when they are added; until then it
uses the default Electron icon (and NSIS's default installer icon) and
prints "default Electron icon is used". The previous configuration
pointed at `build/icon.*`, which never existed (and `launcher/build/` is
ignored by `.gitignore`), so `npm run build:win` failed on main.
