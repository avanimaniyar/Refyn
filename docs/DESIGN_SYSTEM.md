# Design system and page specification
Approved hybrid direction: A editorial studio (home, overview, future landing), C hybrid workspace (explorer, quality, clean, transform, history), B precision studio (analytics, export/report). Desktop-first responsive, accessible keyboard navigation, semantic labels and status text alongside color. Sharp restrained surfaces, whitespace, fine borders, no decorative gradients or bubbly generic dashboard. Mobile layout may stack inspector/config and preserve horizontally scrollable tables.

## Milestone 02 foundations

The lowercase **refyn** wordmark and Home display headline use Instrument Serif. General Sans sets interface headings, Switzer sets body and controls, and JetBrains Mono sets code. The palette, font stacks, spacing, borders, corner radius, focus ring, disabled states and dialog shadow live in `frontend/src/styles.css`. Ash is reserved for decorative use. Native inputs and tables keep browser semantics. The Radix primitives follow the underlying component patterns used by shadcn/ui.

| Font | Source and license | Delivery |
|---|---|---|
| Instrument Serif | [Google Fonts upstream](https://github.com/googlefonts/instrument-serif), SIL Open Font License 1.1 | Local upright Latin WOFF2 from Google Fonts, with license in `frontend/public/fonts`. Georgia fallback. |
| JetBrains Mono | [JetBrains upstream](https://github.com/JetBrains/JetBrainsMono), SIL Open Font License 1.1 | Local regular Latin WOFF2 from Google Fonts, with license in `frontend/public/fonts`. Consolas fallback. |
| General Sans | [Fontshare](https://www.fontshare.com/fonts/general-sans), [ITF Free Font License 2.0](https://www.fontshare.com/licenses/itf-ffl) | Official Fontshare variable webfont. System sans fallback. |
| Switzer | [Fontshare](https://www.fontshare.com/fonts/switzer), [ITF Free Font License 2.0](https://www.fontshare.com/licenses/itf-ffl) | Official Fontshare variable webfont. System sans fallback. |

The ITF license permits self-hosting for a licensee's own site and restricts redistribution through repositories. General Sans and Switzer therefore load from the foundry's CDN. If it is unreachable, the font stack uses system sans. The app sends no selected dataset contents to font providers.

Home demonstrates a single local file selection and labels sample loading as upcoming. The Workspace link opens the empty shell for review. Its context, version and original slots display the absence of a dataset. Undo, redo and export remain disabled until the relevant operations exist. The page specifications below describe future dataset behavior.

## Shared shell
After import: topbar wordmark, dataset breadcrumb, Undo/Redo and Export; collapsible left stone sidebar with dataset name/dimensions, Overview, Data Explorer, Data Quality, Clean, Transform, Analytics, History, Export; active plum stripe and muted selected surface; footer active version and original preserved. Home before import has no workspace sidebar. Loading/error/empty/expired states explicit; disable unavailable actions with explanations. Use reusable table, column selector, inspector, status labels, configuration forms, preview table and approval bar. No dead buttons.

## Workspace headings

Overview, Data Explorer, Data Quality, Clean, Transform, Analytics, History, and Export all use the shared `PageHeading` component in `frontend/src/ui/presentation.tsx`. Every workspace title uses General Sans at weight 600, ink text, the responsive `--page-heading-size` token (24–30px), a 1.12 line height, and 24px of spacing below the heading. Use the shared styles for every route. Keep workspace headings divider-free and place any functional separators within the relevant content section. Instrument Serif remains the typeface for the Refyn wordmark and Home hero.

## Pages
1. Home: editorial serif headline “Clarity begins with data.”, drag/drop and browse, privacy/retention note, three sample datasets. Import configuration preview with metadata, file-specific parsing and sheet selection, confirm before registering dataset.
2. Overview: “Understand your data.”, open divided metric row, quality dimensions, recommendations with contextual links, preview table, original/current selector, methodology details.
3. Explorer: dense spreadsheet-like table, sticky headers, type/completeness indicators, search/filter/sort/visibility controls, backend paging, contextual right column inspector with stats/distribution/actions. Distinguish view-only filtering from committed transformation; explicit conversion to operation.
4. Quality: score and dimension breakdown, issue category tabs, column/status search, issue list and right inspector with evidence, affected rows, recommended treatment, review/accept actions; no automatic mutation.
5. Clean: category tabs missing/duplicates/outliers/text/types; left configuration, right affected records and statistical preview, bottom sticky Discard/Apply bar. Explain methods and losses; highlight actual changed cells only. Outliers retain by default. Conversion failures require explicit decision.
6. Transform: same preview pattern, column and row operations, before/after schema/records and structural impact. No future disabled features in production.
7. Analytics: structured summary panels/table, chart builder left controls/right plot, correlation heatmap and pair details, evidence-backed insight list, original/current scope. Chart types histogram/box/bar/scatter/line/heatmap. Read-only analysis.
8. History: left timeline, selected details and right version comparison; inspect != restore; active/redo states clear, confirmation for restore/reset and branch discard. Operation metadata and equivalent code. Basic record impact preview.
9. Export: version summary, tabs dataset/report/script, format config and preview, unresolved quality warning not blocker. Printable HTML report, readable Python with copy/download. Show only actually supported controls.

All earlier diagrams were conceptual and not pixel-exact assets. Use actual fixture-derived results, not hardcoded mock scores; reconcile differing mock values. Final responsive and accessibility checks required.
