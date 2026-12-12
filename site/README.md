# HGA App Reviews

This pilot turns a local HGA schema 1 JSON report into a limited disclosure. The developer supplies a public name, version and optional statements. There is no upload endpoint, account, persistent store or public index. Only files under `public/` ship.

## Local checks

From the repository root, use Node 22 and Python 3.

```sh
node --test site/disclosure.test.mjs
python3 -m http.server 8764 --directory site/public --bind 127.0.0.1
```

Open http://127.0.0.1:8764/ and use **Share a review** with `plugins/hga/skills/app-review/assets/example-report.json`. Check the preview and missing answers. Consent and copy the link. Open it in a fresh browser profile. Confirm the results match, editing controls are absent and no file contents appear in network requests. Try an invalid link ending in `#r/%` and check recovery. Repeat at a narrow viewport.

The demo uses the tiny-app smoke fixture, reviewed on 2026-12-12 with HGA 1.5.0. The optional answers are illustrative. No evidence is independently reproduced by this website.

## Public format and limits

The v1 fragment contains a JSON array with format version, app name, release version, date, HGA version, fixed-order result codes and answer indexes. Keep old decoders when adding versions. The allowlist in `public/disclosure.mjs` drops all other fields. Never render report HTML. Missing evidence maps to unknown. This is a conservative projection, not full source or report validation.

Anyone can fabricate a link, copy it or change it. No identity, build or evidence is authenticated. The link cannot be withdrawn. Do not include private data. Do not automatically publish from the local review skill. See #167, #168 and #169 for the next steps.

## Cloudflare

Use Wrangler 4 with an authorized account. Review the asset list before publishing. The dedicated Worker uses static assets only. Check the target account and existing Worker before deployment.

```sh
wrangler deploy --dry-run --config site/wrangler.jsonc
wrangler deploy --config site/wrangler.jsonc
```

After deployment, check the response headers from `public/_headers` and repeat the browser checks. To roll back a later update, redeploy the last reviewed revision.
