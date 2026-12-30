# Desktop releases

Keep the signing key offline and outside the checkout. Back it up securely. The installed app trusts the public key in `app/src-tauri/tauri.conf.json`.

1. Bump the app, Cargo package, lockfile and `core/update.py` versions. Update both languages in the changelog. Test and audit the export before tagging it.
2. Keep the GitHub release in draft. Inspect both disk images, the NSIS installer, DEB and AppImage. Verify the versions, architectures and SHA-256 hashes.
3. For each Mac, archive the verified `agentbus.app` from the corresponding disk image at the root of a gzip-compressed tar archive. Preserve executable permissions and symlinks. Name the two files `agentbus_VERSION_aarch64.app.tar.gz` and `agentbus_VERSION_x64.app.tar.gz`. Place these and the five installers together in a separate staging directory.
4. Run `npm ci --prefix app` and `python3 scripts/sign-update.py STAGING --key /secure/path/updater.key`. This creates `latest.json` with five version-bound signatures. Never upload the private key.
5. On macOS with the build resources staged, run `AGENTBUS_RELEASE_DIR=/absolute/path/to/staging cargo test --locked --manifest-path app/src-tauri/Cargo.toml signed_packages -- --ignored`. Check the two Mac archives against their corresponding app bundles. Upload both archives and the manifest alongside the five installers.
6. Match all eight GitHub asset digests against staging before publishing as latest. Verify the public manifest and installer links anonymously.
