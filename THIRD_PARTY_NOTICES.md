# Third-party components

The application's own code is under the MIT licence (LICENSE). These components are included or bundled and keep
their own licences. Versions are those used for the committed build. The full licence texts of the bundled
interface components are in the `licenses/` folder; pypdf's is next to it in `vendor`, PDF.js font licences in
`dist/pdfjs`.

| Component | Version | Where | Licence |
|---|---|---|---|
| pypdf | 7.2.0 | `Application/server/vendor/pypdf` (licence in `pypdf-7.2.0.dist-info/licenses/LICENSE`) | BSD-3-Clause |
| PDF.js (`pdfjs-dist`) | 4.10.38 | bundled in `Application/web/dist` | Apache-2.0 |
| PDF.js standard fonts: Foxit fonts | (with PDF.js) | `Application/web/dist/pdfjs/standard_fonts` (`LICENSE_FOXIT`) | BSD-style licence by Foxit |
| PDF.js standard fonts: Liberation fonts | (with PDF.js) | same folder (`LICENSE_LIBERATION`) | SIL Open Font License 1.1 |
| Inter (`@fontsource-variable/inter`) | 5.3.0 | bundled in `dist/assets` | SIL Open Font License 1.1 |
| Source Serif 4 (`@fontsource-variable/source-serif-4`) | 5.3.1 | bundled in `dist/assets` | SIL Open Font License 1.1 |
| IBM Plex Mono (`@fontsource/ibm-plex-mono`) | 5.3.0 | bundled in `dist/assets` | SIL Open Font License 1.1 |
| KaTeX (and its fonts) | 0.16.47 | bundled in `dist/assets` | MIT |
| marked, marked-katex-extension | 15.0.12, 5.1.13 | bundled | MIT |
| DOMPurify | 3.5.0 | bundled | MPL-2.0 or Apache-2.0 |
| React, React DOM, scheduler | 18.3.1 | bundled | MIT |
| World outline (`src/worldOutline.ts`) | Natural Earth 1:110m via `world-atlas` 2.0.2 and `topojson-client` 3.1.0 (build time only) | generated into the interface | Natural Earth data: public domain. world-atlas and topojson-client: ISC |
| Vite, Tailwind CSS, TypeScript, PostCSS, Autoprefixer | see `Application/web/package-lock.json` | build time only, not bundled | MIT / Apache-2.0 (TypeScript) |

Not included: no proprietary fonts, no Adobe templates or artwork, no Microsoft Office templates. The Word CV
template made by the demo script is generated from scratch by `tests/test_cv.py` (fictional content).

Optional tools the application can call if you have them, not distributed here: Adobe Illustrator, Adobe InDesign,
Microsoft Word, Zotero, Ollama and local models. Each has its own licence terms.
