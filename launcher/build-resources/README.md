# launcher/build-resources

electron-builder's `buildResources` directory (`launcher/package.json`,
`build.directories.buildResources`). Issue #99.

| File | Used for |
|---|---|
| `entitlements.mac.plist` | macOS hardened-runtime entitlements (app and nested executables) |
| `icon.png` | The icon on every system (512x512). electron-builder makes the `.ico` and the `.icns` from it |

`icon.png` is `launcher/mark.svg`, drawn at that size. When the mark changes,
draw it again; `test/icon.test.js` checks that it is there and large enough.
