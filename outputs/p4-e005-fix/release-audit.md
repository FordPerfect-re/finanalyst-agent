# P4-E005-FIX source export audit

| Check | Verified result |
| --- | --- |
| Candidate reviewed | Git snapshot `436b3b3`. ZIP integrity check passed. SHA-256 `d719803f7d3c2571e6f8a239716f129c33615758f6f217e44af4bb0fd6ee621a` |
| Sensitive information | Scanned 1,579 archive files and 2,824 total entries with embedded Excel components. No matches for configured secret values, the Git email, credential patterns or local project paths and links. No real `.env`, Git metadata, internal status or release raw traces in the export |
| Historical version retention | Scanned 1,185 reachable Git blobs, with no known secret value or credential pattern matches. Git history tracks `.env.example` among the root environment files. Ten archived tags verified through `v0.11-research-terminal`. Frozen benchmark files, the P3-E006 evidence and original P4-E005 release records are unchanged against `f72f299` |
| Clean export installation | Python 3.12.14 on macOS arm64, new virtual environment, 66 packages from the lockfile using the existing wheel cache. The cache-free offline attempt lacked wheels. The cache-free online attempt timed out fetching `python-multipart==0.0.34` from the package index after three retries |
| README demo | MSFT and GOOGL, FY2024 and FY2025, revenue and FCF. Archived mode, no model requests, both companies complete, `verified`, HTML/Excel/JSON and trace written |
| GitHub workflow | Read-only permission, checkout credential persistence disabled, 40-character action SHAs, locked install, offline project and benchmark tests, archived report example. GitHub Actions hosted execution awaits approved publication |
| Licensing | Public EDGAR material and dependency terms documented. The proposed MIT license for the original code and docs, the copyright holder name and the publication destination await owner approval. [Release proposal](../../docs/release.md) |

The scan covered the proposed clean export. Original history contains commit identities and project records. Publication of any other tree or history requires a separate review of its contents.
