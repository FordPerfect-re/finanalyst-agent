# GitHub release record

| Item | Status |
| --- | --- |
| Engineering baseline | Local tag `v0.11-research-terminal` at `9ed4ada`, accepted under SYNC-034 |
| Candidate | SYNC-035 approved the independently installed P4-E005 local candidate. The follow-up quality checks are recorded below. Final acceptance is pending |
| GitHub repository / Release | Pending owner approval. No remote was configured at preparation time |
| Project license | Pending owner selection |
| GitHub Actions | Offline verification workflow prepared. GitHub execution begins after it has a repository and authorized push |

The Git history, evaluation rules and original evidence remain in the working repository. For the public source tree, use the clean export below. Git excludes internal project operations and the release integration runs' raw trace directories through `.gitattributes`. Integration summaries and failure answers are included. The export excludes the Git directory, dirty files, ignored environment files and virtual environments.

```bash
mkdir -p dist
git archive --format=zip --prefix=finanalyst-agent/ --output=dist/finanalyst-agent-candidate.zip HEAD
```

Publish the reviewed export to the destination the owner approves. Publishing the original Git history may expose commit identities and internal project links. Review the history as a separate publication decision. The project has no chosen license yet. Material from dependencies and data sources retains its original terms. [GitHub repository licensing](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)

## Data and dependencies

Financial facts come from public SEC EDGAR Submissions and Company Facts. The archived dataset contains selected financial facts, original 10-K links and identifiers, and computed tables. The research examples and screenshots were generated from those archived inputs. The project follows SEC fair-access guidance for automatic access. The bundled financial facts and linked SEC materials have their own provenance and are not relicensed by a future project code license. [EDGAR API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · [SEC reuse and user-agent FAQ](https://www.sec.gov/about/webmaster-frequently-asked-questions)

Direct Python dependencies at the candidate lockfile are listed below. Their packages are installed from the registry and the project does not vendor those libraries or a virtual environment. Transitive dependencies are pinned by `uv.lock`, with their individual license notices available in the package distributions.

| Dependency | Locked version | Distribution license metadata |
| --- | --- | --- |
| Altair | 6.3.0 | BSD 3-Clause |
| LangGraph | 1.2.24 | MIT |
| LangGraph SQLite checkpoint package | 3.1.3 | MIT |
| openpyxl | 3.1.5 | MIT |
| Streamlit | 1.67.0 | Apache-2.0 |

DeepSeek is used as a remote API for optional planning. Its credentials are supplied outside the repository, and replay uses fixed responses. Live integration summaries record outcome, coverage and usage. Raw benchmark results and failure evidence retain their original evaluation scope. [Release validation](../outputs/p4-e005/README.md)

## P4-E005-FIX quality checks

The original three-year plan rejection and historical scores remain archived. The follow-up uses the same prompt to isolate planner behavior. It records an unnecessary model clarification before the fix and fully verified coverage after the fix, with a live DeepSeek request and archived SEC responses in each run. All 192 automated tests pass. The four historical harnesses each pass 24/24 frozen Benchmark v1 offline cases. Direct SEC verification of Microsoft and Alphabet completed with four endpoint calls and two issuer checks. HTML, Excel and JSON reports were generated. [Follow-up validation](../outputs/p4-e005-fix/README.md)

The release workflow uses read-only repository permissions, SHA-pinned GitHub Actions, and locked dependencies. It runs offline project tests, benchmark tests and the archived demonstration without SEC or DeepSeek credentials. The README separates these commands from opt-in network research. The candidate excludes local configuration, internal project records and the raw release-integration traces. [Workflow](../.github/workflows/ci.yml) · [English README](../README.md) · [中文 README](../README.zh-CN.md)

## Proposed public release

Use MIT for original project code and documentation with the copyright holder's approved name. Apache-2.0 is an option if the owner wants an explicit patent grant. Preserve the provenance and separate terms of SEC filing material, third-party dependencies and remote API use. [MIT text](https://choosealicense.com/licenses/mit/) · [Apache-2.0 text](https://choosealicense.com/licenses/apache-2.0/) · [SEC reuse FAQ](https://www.sec.gov/about/webmaster-frequently-asked-questions) · [DeepSeek Open Platform terms](https://cdn.deepseek.com/policies/en-US/deepseek-open-platform-terms-of-service.html)

After approval of the license, copyright notice and GitHub destination, prepare a clean public `finanalyst-agent` repository from the reviewed source archive. Use a GitHub `noreply` address for the public root commit. Retain the working repository, its tags and original evidence locally. Verify the hosted Actions run, then create an initial `v0.12.0` release with reproducible archived research instructions and the sanitized evaluation summary. [GitHub commit email documentation](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference)
