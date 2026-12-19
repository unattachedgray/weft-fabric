# Repository map

- Authored HTML: `site/pages-src/<slug>.html`
- Search/manifest sidecar: `site/pages-src/<slug>.md`
- Shared doc additions: `site/pages-src/{reskin.css,makeover.css}`
- Builder: `site/tools/build-page.py`
- Generated artifacts: `site/public/pages/`
- Manifest: `site/public/pages/index.json`
- Document RSS: `site/public/pages/docs.xml`
- Verification: `site/tools/{verify-page,verify-live,verify-spa,check-links}.mjs`
- Format reference: the repository's `docs/doc-pages-template.md`
- Theme handoff reference: the repository's `docs/theming.md`

`verify-page.mjs` may contain historical expectations tied to a flagship
document. Read its assertions before interpreting failures. A new undeployed
slug also makes its canonical live URL fail link checking by definition; this
does not excuse broken external source links.
