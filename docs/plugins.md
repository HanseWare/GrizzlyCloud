# Standalone plugin packages

Open **Plugins** and select a ZIP from a trusted source. Review the manifest and confirm installation. Packages stay disabled until enabled. Enabled packages appear in the associated navigation section. Disable a package to remove its shortcut, or delete it to remove its local copy. No package is automatically downloaded or updated. Keep a copy of the original ZIP.

Place a single `plugin.json` next to UTF-8 `index.html`. The following example describes a local standalone tool.

```json
{
  "pluginName": "Chapter calculator",
  "description": "Calculate running times locally",
  "author": "Local tools",
  "version": "1.0",
  "standalone": true,
  "teddyCloudSection": "tonies"
}
```

The section can be home, tonies, tonieboxes, settings or community. The ZIP and expanded contents are each limited to 8 MiB. A separate 24 MiB expansion budget limits repeated embedded asset references. Use relative paths for supported local assets. Stylesheets with nested external dependencies, module graphs, unrestricted HTTP requests and plugins that rely on the TeddyCloud administrator API may not work.

The browser runs the document with scripts inside a sandboxed iframe, without same-origin permission. The initial document uses a restrictive content security policy. This is not a security guarantee for arbitrary code. Scripts can still consume resources or present deceptive content. Never type credentials into a plugin or install untrusted code. An administrator should review the ZIP before installation.

The [community announcement](https://forum.revvox.de/t/introducing-teddycloud-plugins/3067) and [package directory](https://github.com/henryk86/TeddyCloudPlugins) provide context for the metadata. GrizzlyCloud does not redistribute those packages. Synthetic tests cover import, validation, activation, isolation and deletion in `tests/test_plugins.py` and `frontend/e2e/plugins.spec.ts`.
