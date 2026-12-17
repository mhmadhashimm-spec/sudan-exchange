# Sudan exchange rates: automatic bulletin checks

The project now includes a GitHub Actions workflow that checks the public Telegram preview for `@sudan_xe` and the public Sudanakhbar rates RSS feed every 10 minutes. It updates `rates.json` only when it finds a newer, complete, explicitly labelled market-rate bulletin. Buy and sell rates are stored separately. It does **not** invent either side for currencies or directions missing from the bulletin; the app shows `—` for those.

The Facebook group could not be read automatically (Facebook returned HTTP 403), so it is not used by this updater. The currently accessible Sudanakhbar feed may publish a preliminary note first; the updater deliberately ignores it until a complete table is available. The article may update once per day or less, so checking every 10 minutes does not mean the underlying market rate changes every 10 minutes.

## To activate the 24/7 server-side checks

1. Create a GitHub repository with the default branch named `main` (a public repository is the simplest way to use GitHub Pages at no cost).
2. Upload the contents of this folder to the repository root, including `.github/workflows/`.
3. In the repository, enable **Actions** and allow workflows to write repository contents.
4. Go to **Settings → Pages** and set the publishing source to **GitHub Actions**.
5. Run **Actions → Check Sudan market bulletin → Run workflow** once, or wait for the scheduled run. GitHub scheduled jobs are approximate and may start a little later than the exact ten-minute mark.
6. The `Deploy exchange-rate page` workflow publishes the initial site. Later, when a new complete bulletin is detected, the checker commits the new `rates.json` and publishes the updated page.

The page fetches `./rates.json` from the same hosted site, checks it every 10 minutes while open, and also fetches the latest saved file when opened again. To have an APK receive the updated data, its WebView must load the hosted page (or the APK must be configured to fetch the hosted `rates.json` URL); an APK containing only an offline copy of `index.html` cannot receive new server data. The deployed Pages URL will be shown in the repository's **Settings → Pages** after the first successful deploy.

## Data limitations

- Current fallback buy/sell rates are from the latest complete public Telegram post found: `https://t.me/sudan_xe/184`, timestamped 17 December 2026 at 09:03 UTC.
- The scheduled updater uses the newest complete Telegram or Sudanakhbar bulletin it can read. It only shows currencies and buy/sell sides actually reported in that bulletin.
- The automatic poller currently uses the public Sudanakhbar RSS feed and accepts only complete currency tables. Newer preliminary posts are ignored.
- Public sources can disagree, contain errors, or publish late. The app preserves the cited source, article link, and source timestamp in `rates.json`.
- This workflow is prepared in the project but is **not yet running on an external host**. It becomes active only after the repository is uploaded and GitHub Actions/Pages are enabled.
