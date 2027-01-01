# Check and reconstruct the renderer source set

R5C uses FrameOS base c4aa43beae820167b46eda60ea605ce26f61af05 with local changes. The [input map](../components/renderer/inputs.tsv) selects the exact version of each file, including overrides in the delta directory. Use these bytes to avoid reapplying patches. The source ZIP carries 864 of the 866 files. Two TLS tests marked `@frameos` contain upstream sample private keys. They are read from the pinned public Git objects, never from local credentials.

From the root of an authenticated, extracted source package in an empty build environment, use Git and Python 3.10 or later. Supply the path to the original ZIP. The fetch is unnecessary if you have a trusted local clone containing that commit.

```sh
git init --bare frameos-base.git
git -C frameos-base.git fetch --no-tags --depth=1 https://github.com/FrameOS/frameos.git c4aa43beae820167b46eda60ea605ce26f61af05
python3 -I -B components/renderer/renderer.py /path/to/source.zip --frameos frameos-base.git --tar renderer.tar
```

The helper checks all 866 SHA-256 values before writing a new uncompressed source tar. Omitting `--tar renderer.tar` only checks the inputs. Keep the two test keys confined to the disposable test environment.

The historical [runtime recipe](../image/build-frameos-runtime.sh) expects the [Nim checksum file](../components/renderer/nim-prebuilt.sha256) under .github in its source root. The captured nimble.paths refers to /mnt/steve-factory-build/.touch-runtime-build. Use that path inside a disposable Linux build guest. Extract the source tar there with a fresh sources/frameos folder and matching home/.nimble tree. Preserve the patched dependency versions in that tree.

The [dependency table](../components/renderer/dependencies.tsv) identifies base commits. The QuickTS static input was 2026-06-04-quickts.5 with SHA-256 00a3de65c6ee73d5c429ca218b79c99722d82a4da57b2a87a1ef74d2338f6e5e. The installed ARM64 renderer had SHA-256 2f582f97f2b7efdb58a6d839f3896d1713beb7bc13f7f556055b2d71912fe305. Source reconstruction alone does not reproduce the installed program. The source archive for the static library is included below. The compiler environment, generated assets, final link procedure and independent rebuild still need verification.

## Shared web sources

The renderer build imports shared components from the FrameOS frontend. The archive includes the 411 files from the pinned frontend directory, plus 14 files for the app generator. The [build script](../upstream/frameos/frontend/build.mjs) uses [the app generator](../upstream/frontend/scripts/generateRepoApps.mjs) and shared public assets. Keep the directory layout, [workspace definition](../upstream/pnpm-workspace.yaml) and [lockfile](../upstream/pnpm-lock.yaml) together. A clean production build of the web scripts and stylesheet still needs verification against the captured outputs.

The embedded Codicon font matches the dev, esm and min font copies packaged in Monaco Editor 0.43.0. Review its [provenance](../components/renderer/monaco/origin.json), [license](../components/renderer/monaco/LICENSE) and [third-party notices](../components/renderer/monaco/ThirdPartyNotices.txt). An exact font match does not establish the full bundle's origin or clear all bundled artwork and dependencies.

## R5C changes

The 30 December 2026 [font parser change](../review/r5c/font.patch) limits nested glyphs and component counts. The [HTTP change](../review/r5c/response.patch) bounds response processing and rejects invalid chunk lengths. Both are already applied. The [source and binary identities](../review/r5c/changes.json) and [renderer build record](../review/r5c/BUILD.json) identify this version. Use the R5C_offset column in the [embedded asset inventory](../components/renderer/web-assets.tsv). The other offsets identify earlier builds.

## QuickTS inputs

The original [source tarball](../components/quickts/quickjs-2026-06-04-quickts.5.tar.xz) matches the [FrameOS release](https://github.com/FrameOS/quickts/releases/tag/v2026-06-04-quickts.5) and the source digest in the [build receipt](../components/quickts/receipt.json). Its SHA-256 is 39c058cf3cd0998c522328328d0b918cf814ce971a8fee1ceefc53f4526323b5. Keep upstream CI metadata inside the archive out of your automation. The five headers and [license](../components/renderer/LICENSE.quickts) match the saved build inputs.

The [recipe](../components/quickts/Dockerfile.quickjs) and [manifest](../components/quickts/manifest.json) describe the Debian Bookworm ARM64 build. Check the base image and tool versions before any rebuild. The static library digest in the receipt matches the renderer record. The archive omits the compiled library.
