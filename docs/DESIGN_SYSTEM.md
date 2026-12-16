
## Data Quality workspace

Data Quality uses the shared PageHeading and workspace shell. A compact circular meter pairs the numerical score with assessment coverage and methodology. The dimension grid sits beside it when space allows and stacks on narrow screens. Horizontal plum bars appear only for available dimensions. Dimension cards retain passing counts, applicability reasons, original and effective weights, and rule explanations. The issue table uses written priorities and an explicit severity filter. Evidence opens in a wider, viewport-bounded variant of the shared dialog. It shows positions in the assessed version and exposes stable row IDs in expandable technical details. The Explorer link filters to exact issue membership. Outliers show finite and excluded observations, method, readable bounds and expandable full-precision bounds in a compact table. Expandable recommendations use the main workspace scroll. Identical outlier advice for one column shares a UI row with separate evidence links and per-method counts. Narrow workspaces start with the sidebar collapsed, keeping icon navigation, the version and the workspace end control accessible. Tables scroll locally on narrow screens. The Overview quality summary links to the full assessment.

## Transform workspace

Transform uses the shared PageHeading and two thin-bordered panels. Configuration and review sit side by side on wide screens and stack on narrow screens. The comparison table labels current and candidate values explicitly and highlights the candidate with the selected-surface token. Apply uses the primary treatment, while Discard uses the outline treatment. Version context, preview expiry and success or failure appear in the workspace alongside the controls.

Clean shares the Transform configuration and review panels. Keyboard-accessible category tabs wrap on narrow screens and leave the operation selector in the configuration panel. Recommendation links select the matching category and operation for the current version. Method-specific helper text explains treatment choices, scope and rounding before preview. Review formats numerical metrics with the same magnitude-aware rules as Data Quality and exposes exact values in expandable details. Compact semantic notes distinguish information, risks and blocked conversions. Blocked evidence labels the candidate unchanged and omits the selected-surface highlight. Outlier removal evidence shows the stored flagged value, version-row position and an identifier column where available. Technical row references are expandable. The latest operation feedback clears when the user edits the configuration or starts another action.

## Milestone 09 Transform controls

Columns, Rows and Ordering use the category tabs shared with Clean. The column chooser displays names and types, supports search, and applies its bulk select action to the visible search results. Column reordering supports drag-and-drop and focusable Up and Down buttons. Filter conditions and sort keys use compact labeled field groups. The review panel presents the operation's metrics, column layout or configured rules, bounded evidence and warnings. Narrow screens stack configuration above the review. Dropping or excluding data warns about the resulting active version and explains that earlier versions keep their data during workspace retention.

## Milestone 10 History controls

History uses the shared PageHeading and tabs for Version history and Compare versions. The newest-first timeline uses selectable buttons and text labels for active, original and redoable states. The details and timeline stack on narrow screens. Comparison uses compact tables and shared stored-value rendering, with technical references behind expandable details. The restore action uses a secondary button and the shared candidate review. Topbar Undo and Redo use accessible names, tooltips and mutation feedback. Navigation with an unapplied preview opens a confirmation dialog, while branch replacement requires a candidate-specific checkbox in the review.

## Milestone 11 Analytics controls

Analytics uses the shared PageHeading and five keyboard-accessible tabs. Chart panels place compact selectors near the results and use tabular alternatives with shared number formatting. The charts use subtle stone gridlines, restrained categorical colors and a two-sided Pearson scale centered at zero. Plotly controls are limited to local zoom, pan and reset. On narrow screens selectors wrap and wide tables scroll inside their own regions. Statistics and correlation tables use minimum column widths to keep counts and short headers readable. Tied modes expand on demand to keep summary rows compact.

## Milestone 12 Export controls

Export shares the workspace heading and compact controls. The selected version and quality summary sit above separate dataset and report panels. Controls describe format-specific fidelity changes near the download button. The panels stack on narrow screens. Loading, failure and initiated-download messages reflect actual request outcomes.

## Milestone 13B workspace refinements

Transformation reviews keep one sticky in-flow action group above the evidence. Branch approval stays with the actions, and focusable evidence tables scroll horizontally at narrow widths. Configuration feedback identifies missing fields before preview submission. The History timeline puts the operation next to its version context, and its detail panel preserves exact parameters in a disclosure. Comparison keeps percentages intact and wraps coverage within each column. The restore control uses the secondary treatment. Long filenames wrap in Explorer and Overview, while the compact topbar truncates the visible label and exposes the full filename in its title.

### Operator-provisioned typography

The official General Sans and Switzer packages permit self-hosting for the operator's own site under the ITF Free Font License. Public repository redistribution is outside that permission. Refyn requests provisioned fonts from its own origin. Each operator downloads their licensed copies from Fontshare and provisions the files before building. Keep the per-family license notices alongside the unmodified font files in the ignored operator directory. Do not add these files to source control or distribute the build as a public archive containing them. [ITF Free Font License](https://www.fontshare.com/licenses/itf-ffl) · [General Sans](https://www.fontshare.com/fonts/general-sans) · [Switzer](https://www.fontshare.com/fonts/switzer)

After extracting the official packages, copy the files to these paths relative to the repository root.

| Official package file | Local destination |
| --- | --- |
| General Sans `Fonts/WEB/fonts/GeneralSans-Variable.woff2` | `frontend/public/fonts/operator/general-sans.woff2` |
| Switzer `Fonts/WEB/fonts/Switzer-Variable.woff2` | `frontend/public/fonts/operator/switzer.woff2` |
| General Sans `License/FFL.txt` | `frontend/public/fonts/operator/general-sans-license.txt` |
| Switzer `License/FFL.txt` | `frontend/public/fonts/operator/switzer-license.txt` |

Run `npm run build` from `frontend` after provisioning. Verify both font requests return 200 from the app origin in the browser network panel. Vite adds each operator font declaration only when its file is present. A checkout without the operator files uses the configured system fallbacks. Instrument Serif and JetBrains Mono use the repository's existing local files.

## Type and policy evidence

Use the shared TypeEvidence disclosure next to the active logical type. Its summary names the suggestion and role. Expanded details show coverage, counts, candidate formats and quoted examples. Keep confirmed conversion provenance separate from suggestions. Show physical and policy exclusions separately wherever a policy changes missing totals. The inspector links to the current version's Clean configuration. Policy previews may report zero stored cell edits.

## Batch 2 analytical controls

Analytics uses seven keyboard-accessible tabs. The method selector changes both the heatmap and the accessible table. Covariance uses a table because its units have no universal fixed color range. Sensitivity bars share a zero midpoint and signed scale. Tables retain exact values through the existing disclosures. Missingness links carry the active version and column. Transformation reviews expose a collapsible Statistical impact table beside the existing approval flow.

## Batch 3 contextual controls

Inspector links retain the selected column and active version. Cell flags carry visible text for physical gaps, policy exclusions and quality findings. Clean keeps fuzzy suggestions inside category mapping with unchecked choices and editable labels. Features shows only controls for the selected method. Review discloses fitted values separately. Custom validation stays in a disclosure alongside the structural assessment.

## Refyn Next Batch 4

Pipelines uses the existing two-panel workspace. The ordered step list has keyboard-operable move, enable and remove controls. The review panel contains explicit input bindings, drift, lineage and confirmation before candidate generation. The existing approval bar handles commit and discard. Advanced selectors and custom checks can be edited as JSON. Save a JSON draft before reassessing. Code export actions remain disabled when the visible compatibility report lists unsupported steps.

## Batch 6A workspace polish

The sidebar separates exploration, preparation, analysis and version management with spacing and thin rules. At short desktop heights, compact rows keep the active version and End workspace visible. On phones the rail closes after navigation. Datasets in the top bar opens the active dataset selector. Expand Combine datasets for mapping and joins.

Keep scenario columns wide enough for whole words and scroll wide tables within their labeled regions. Sticky row headers retain context in statistical summaries and correlation matrices. Use the shared magnitude formatter for assessment statistics. Preserve exact numeric boundaries in histogram labels. Describe chart direction in words and retain numeric table alternatives. The statistical impact disclosure counts the measures available for review. Advanced pipeline editors describe the expected JSON shape inside the disclosure.
