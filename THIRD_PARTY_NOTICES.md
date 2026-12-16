# Third-party notices

Refyn's [MIT license](LICENSE) covers original project code. Dependencies retain their own copyrights and terms.

- [Frontend production package texts](docs/FRONTEND-LICENSES.txt) group identical notices by installed version from the [lockfile](frontend/package-lock.json). These include React, Router, Radix, Plotly and Lucide. The installed react-remove-scroll-bar package omitted the text, so the file includes its upstream MIT notice. Keep applicable license comments and embedded vendor notices with distributed bundles.
- [Instrument Serif](frontend/public/fonts/Instrument-Serif-OFL.txt) and [JetBrains Mono](frontend/public/fonts/JetBrains-Mono-OFL.txt) ship with their SIL Open Font License texts. Preserve both notices with the fonts.
- General Sans and Switzer are operator-provided under separate Fontshare terms. The screenshots show a local installation. Do not redistribute the operator binaries or a local build containing them. See [font provisioning](docs/DESIGN_SYSTEM.md#operator-provisioned-typography).
- The [Python runtime lock](backend/requirements.txt) installs third-party wheels separately. Preserve package license directories and bundled library notices, including numerical libraries, when distributing an environment or image. Check the actual platform wheels before binary distribution.
- Development dependencies are listed in the frontend lock and [Python development lock](backend/requirements-dev.txt). These include Lightning CSS and Hypothesis under MPL-2.0 and caniuse-lite under CC-BY-4.0. Build tools and their caches are excluded from the source release.
