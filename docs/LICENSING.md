# Components and licensing

Caribou combines software, firmware and artwork from several projects. Each component has its own terms. Read the license files, source materials and component notices that accompany the verified release before reusing any part of it. This guide summarizes the accompanying notices. The [source inventory](SOURCE.md) describes which materials are included. Some build inputs and redistribution terms remain unresolved.

| Component | Where to look |
| --- | --- |
| FrameOS renderer and scene engine | [FrameOS source and license](https://github.com/FrameOS/frameos/tree/c4aa43beae820167b46eda60ea605ce26f61af05). Caribou adapts scenes, events, input and the surrounding frame software. The renderer also uses Pixie, Mummy and other libraries. |
| Linux kernel and board support | [Orange Pi kernel source](https://github.com/orangepi-xunlong/linux-orangepi/commit/20ff82334eb2e634b465da3933e0677bc423603d). Caribou carries additional kernel and driver changes. The upstream tree alone does not reproduce the build. |
| Debian and bundled software | Debian packages provide copyright files with the installed documentation. Check the component notices for the display and radio drivers, fonts, Node.js, Matter.js, SQLite, OpenSSL, Tailscale, Caddy and other dependencies. |
| Boot and radio components | The board uses separate startup programs, firmware and radio configuration files. Their source and redistribution terms require separate review. |
| Artwork and recordings | Check the artwork and audio notices separately before reusing these assets. |

See [Credits](CREDITS.md) for the people and projects behind Caribou. If you find a missing attribution, report the component name, release version and build number without sending personal files.

## Source package details

The project identifies its Caribou and Steve source contributions as AGPL-3.0-only, subject to existing file and component notices. See the [GNU Affero General Public License](../LICENSE). The SD image brings together software, firmware, artwork and recordings with different terms.

| Component | Attribution and scope |
| --- | --- |
| FrameOS | The [FrameOS project](https://github.com/FrameOS/frameos) provides the renderer and scene engine. See the [upstream license](https://github.com/FrameOS/frameos/blob/c4aa43beae820167b46eda60ea605ce26f61af05/LICENSE). Caribou adapts input handling, events, scenes and application behavior. |
| Renderer dependencies | The adapted Pixie and Mummy sources retain their [Pixie](notices/LICENSE-Pixie) and [Mummy](notices/LICENSE-Mummy) notices. |
| Linux and board components | The K13 kernel derives from [Orange Pi kernel sources](https://github.com/orangepi-xunlong/linux-orangepi/commit/20ff82334eb2e634b465da3933e0677bc423603d) with local board, networking and driver changes. Boot0, U-Boot, monitor, SCP, radio firmware and board data are separate components. |
| Debian | Package notices are available on the system under `/usr/share/doc/<package>/copyright`. See the [Debian swirl attribution](DEBIAN_LOGO.md). |
| Other components | [Matter.js](https://github.com/project-chip/matter.js), [node-qrcode](https://github.com/soldair/node-qrcode), Tailscale, Caddy, terminal tools, fonts and their dependencies retain their component notices. |
| Media | Project artwork and recordings are separate from the source license. The project owner confirmed permission to include the ten cowbell quote recordings with this beta. No separate permission to reuse the recordings is offered here. |

This index identifies components. Preserve the original notices, full license texts and corresponding sources that accompany the software. [Project credits](CREDITS.md)

## Where to find notices and source information

- The [package table](../components/active-packages.tsv) lists package and source versions. For each populated copyright digest, open the matching file under `components/notices/by-hash/` with the `.txt` extension. Standard license texts are under `components/notices/usr/share/common-licenses/`.
- Tailscale uses its [Go notices](../components/go/tailscale/Go-notices.txt) and [license](../components/go/tailscale/LICENSE). Caddy's module list and [notices](../components/go/caddy/Go-notices.txt) are in the adjacent Caddy directory.
- The [FrameOS license](../upstream/LICENSE) and [upstream license at the fork point](../upstream/LICENSE.at-fork) are included. The panel uses [Project Nayuki's QR code generator](../steve5150/vendor/PROVENANCE.json). Its [implementation](../steve5150/vendor/qrcodegen.py) includes the MIT notice.
- See the [kernel changes](../components/kernel/patch-order.tsv), [Linux license](../components/kernel/COPYING), [firmware inventory](../components/firmware/inventory.tsv) and [build notes](../components/BUILD.md). The inventory records unresolved items explicitly. An inventory entry by itself does not establish permission to redistribute a component.
- Read the [source inventory](SOURCE.md) before using this collection to build software.

## Renderer and recovery cross-check

Keep the [QuickTS notice](../components/renderer/LICENSE.quickts), [Mummy notice](../review/renderer/LICENSE-Mummy) and [Pixie notice](../review/renderer/LICENSE-Pixie). The [dependency list](../components/renderer/dependencies.tsv) records the 16 base revisions. Check individual source headers, notices, additional dependencies and local changes before redistribution.

The [recovery ELF table](../components/recovery-elf.tsv) compares regular ELF files under usr, lib, bin and sbin with the same paths on the active partition. The recovery system has no dpkg status file. Of 2,203 matched files, 1,882 map to active package lists and 321 to the installed kernel module table. Blank package fields designate the latter. This does not cover scripts, non-ELF data, firmware, raw boot areas or embedded library notices.

See the [shared web sources and bundled font](RENDERER.md#shared-web-sources) for the Monaco Editor license and third-party notices.

## R5C notice checks

The [firmware references](../components/firmware/references.tsv) supplement the image inventory with matching rules and notice digests. The five rows marked OPEN cover two Wi-Fi files, the Bluetooth patch and its table, and the board configuration. The AIC notice is associated with the matching ADID only. Review any hardware restrictions before use.

The [bundled software notices](../components/notices/bundled.txt) include Node.js, Matter.js and its npm dependencies, Python packages and HEIF conversion tools. The [memtester credit](../components/notices/boot-memtester.txt) comes from U-Boot. Read it with the [GPL version 2 text](../components/notices/usr/share/common-licenses/GPL-2).

Boot0, the monitor and the system control processor firmware still need a documented basis for distribution. The exact U-Boot source, configuration and build steps also need confirmation.
