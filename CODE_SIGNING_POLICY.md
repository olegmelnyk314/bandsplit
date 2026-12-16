# Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org)

## What is signed

Only `BandSplit.exe`, built from this repository by the [GitHub Actions workflow](.github/workflows/build.yml)
on GitHub-hosted runners. Every release is signed only after manual approval.
BandSplit is MIT-licensed and contains no proprietary code.

## Team roles

- Committers and reviewers: [olegmelnyk314](https://github.com/olegmelnyk314)
- Approvers: [olegmelnyk314](https://github.com/olegmelnyk314)

All team members use multi-factor authentication for GitHub and SignPath.

## Privacy

BandSplit processes songs locally on the user's computer: audio files, split tracks and projects are never uploaded anywhere.
The program connects to the internet only for the following purposes:

- **Update check** (can be turned off in Settings): reads the latest release from the GitHub API (`api.github.com`).
  No personal data is sent.
- **First-run installation of components**, started by the user: downloads `uv` (GitHub), Python (python.org package on
  `api.nuget.org`), PyTorch (`download.pytorch.org`), Python packages (PyPI) and the separation / recognition models.
- **Lyrics search**, only when the user asks for it: the song title and artist are sent to [LRCLIB](https://lrclib.net).
- **Bug reports**, only when the user clicks “Report this error”: a pre-filled GitHub issue opens in the browser;
  nothing is sent until the user submits it themselves.

Third-party privacy policies: [GitHub](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement),
[PyPI / Python Software Foundation](https://policies.python.org/pypi.org/Privacy-Notice/).

## Uninstallation

Settings → “Uninstall BandSplit…”, or Windows Settings → Apps → Installed apps → BandSplit → Uninstall.
