# ClaimCheck

ClaimCheck reads a repository README, lists claims a reviewer could check, and compares them to code and benchmark files in that repository. Marketing that names no behavior, number, property, or compatibility is kept, marked not checkable, and left out of the verdict list.

This repository is **pre-alpha**. Extraction, evidence retrieval, verdicts, and a composite GitHub Action are in the tree. The action has been executed on a GitHub-hosted runner, in replay mode, in [Self-check run 48868219690](https://github.com/KaungMyatNaing9/claimcheck/actions/runs/48868219690).

## What works now

- `claimcheck extract` asks an OpenAI-compatible chat model for claims, checks that each quote is in the README, stores the line the quote occupies, and retries when the response is not valid JSON of the expected shape.
- Claims have a kind: `benchmark_number`, `feature`, `property`, `compatibility`, or `other`.
- `claimcheck scan` writes `report.md` and `report.json` with one verdict per checkable claim. Evidence is a file path and line copied from the repository.
- Evidence comes from three places: a Python AST symbol index (other text files get a `def` / `class` / `function` / `fn` line pattern), a lexical text search, and parsers for JSON, CSV, and log files.
- A percent or an `Nx` ratio in a claim is compared in code to parsed measurements whose metric name shares a word with the claim. `90%` agrees with `0.90`. A bare integer such as the 5 in "recall at 5" is not treated as the score.
- The model may cite only lines that retrieval returned. `supported` and `contradicted` are dropped when the citation is not one of those lines.
- `contradicted` is kept only when the cited line shares the claim's words or is a disagreeing measurement, a second model pass sets `confirm` to true, and a re-read of a benchmark file still shows the same number. Otherwise the label becomes `unverifiable` and the report says what it was downgraded from.
- A git URL, or any path passed with `--revision`, is cloned with `git clone` into a temporary directory. `--revision` checks out that commit in the clone. The directory is removed after the report is written. A local directory without `--revision` is read in place.
- `eval/` scores extraction recall and, separately, verdict labels. Coarse-mapping rows are counted apart from the others. `eval/run_live.py` runs those scorers after a live extract and scan. See [eval/README.md](eval/README.md).
- A composite action in `action.yml` runs a scan and appends the report to the job summary. Pull request comments are off unless `comment` is true. `fail-on` defaults to `none`; `contradicted` fails the job only for that label. When base and head commits are provided, the summary lists claims whose README line or cited evidence line is in the diff. The example workflow is [docs/example-workflow.yml](docs/example-workflow.yml). It is not installed under `.github/workflows`, and that example has not been run. [`.github/workflows/self-check.yml`](.github/workflows/self-check.yml) calls this action with `uses: ./`, the replay file `fixtures/tiny_repo_replay.json`, and no secrets. To run the action in another repository, copy [docs/other-repo-workflow.yml](docs/other-repo-workflow.yml). That file pins `KaungMyatNaing9/claimcheck@v0.3.0`. The tag does not exist until Kaung releases it, and this repository does not create the tag. Tests call the action's Python entry point with a recorded response and do not post comments. See [docs/github-action.md](docs/github-action.md).

## What this version will not do

- `not_found` means the symbol index and the text search returned no line. A paraphrase that uses different words can be missed. The report's limitations section says this.
- A benchmark number with no related metric in a JSON, CSV, or log file is `unverifiable`. It is not called false just because the number is absent.
- The symbol index does not resolve types, imports, or non-Python grammars beyond the line pattern above.
- Search is not semantic. There is no embedding index.

## Planned

Not implemented:

- Partial clones. A remote URL is a full `git clone`, so a large repository takes as long as git takes.
- Publishing the action to a marketplace. The workflow file in `docs/` is an example and has not been run.

## Install

Python 3.10 or newer, and `git` if you pass a URL or `--revision`.

On Debian or Ubuntu, if `python3 -m venv` says that ensurepip is not available, install the `python3-venv` package and run that command again. The commands below use `python3` because a fresh machine may not have `python` on `PATH`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

After activation, `python` and `claimcheck` are the ones inside `.venv`. The `[dev]` extra, installed in [Development](#development), adds pytest and ruff. You do not need it for the commands below.

## Usage

Recorded responses, no API key and no network.

`examples/northwind/` is a fictional README with no code beside it. The "under 50 ms" sentence is part of that fiction, not a measurement of ClaimCheck. Scanning it labels the feature and compatibility sentences `not_found` and the timing sentence `unverifiable`, because there is nothing else in that directory to cite.

```bash
claimcheck extract examples/northwind \
  --replay examples/sample_extract_response.json

claimcheck scan examples/northwind \
  --replay examples/sample_extract_response.json \
  --output-dir /tmp/claimcheck-sample
```

`fixtures/tiny_repo` is a synthetic tree. Its hand-labeled claims cover each verdict label, a percent compared with a fraction in a benchmark file (the 90% and 0.90 case above), an `Nx` ratio, a bare "recall at 5" that is not a score, paraphrases that do not share words with the code, and claims the files do not settle. `eval/ground_truth/tiny_repo.json` marks the rows synthetic. The recorded responses are `fixtures/tiny_repo_replay.json`.

```bash
claimcheck scan fixtures/tiny_repo \
  --replay fixtures/tiny_repo_replay.json \
  --output-dir /tmp/claimcheck-tiny
```

`extract` prints the claims. `--json` prints them as JSON, and `--output` writes that JSON to a file. The northwind recording cites line 1 for a quote that is on line 7. The command stores line 7 and prints a warning.

A live model is optional. The client sends `POST {base URL}/chat/completions`. The base URL is the API root, the part that ends in `/v1`, not the full completions URL. ClaimCheck speaks that OpenAI-compatible API only. `CLAIMCHECK_PROVIDER` accepts `openai`, `ollama`, or `llamacpp`. Any other name, or a host such as `api.anthropic.com`, stops before a request and names the supported providers.

The default base URL is `https://api.openai.com/v1`. That host requires a key. If the key is missing, the command exits and does not call the network. Ollama and llama.cpp do not need a paid key. Ollama's provider value uses `http://127.0.0.1:11434/v1`. llama.cpp's uses `http://127.0.0.1:8080/v1`. Set `CLAIMCHECK_BASE_URL` when the server listens somewhere else. Tests cover this with a fake server, not a running Ollama or llama.cpp.

```bash
export CLAIMCHECK_PROVIDER=ollama
export CLAIMCHECK_MODEL=llama3.2
unset CLAIMCHECK_API_KEY

claimcheck scan path/to/repo
```

`OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_API_KEY` are used when the `CLAIMCHECK_*` variable is unset. There is no default model. `CLAIMCHECK_TIMEOUT` is seconds, default 60.

`--replay` accepts a JSON list of strings, or `{"responses": ["...", "..."]}`, one model response per call in order: extraction, then one verdict per claim that has evidence to show, then a confirmation call after each proposed `contradicted` label. Any other file is a single response.

```bash
claimcheck scan https://example.com/some-repo.git --revision <commit>
```

That clones into a temporary directory. Tests cover this with a local `file://` repository. A remote host was not cloned.

## Labels

| Label | When this version uses it |
| --- | --- |
| `supported` | The model cited a retrieved line, and for a number the parsed measurement agrees. |
| `not_found` | The symbol index and text search returned no line. |
| `contradicted` | The cited line is counter-evidence and the second pass confirmed it. |
| `unverifiable` | The files are not enough, the citation was not retrieved, or the second pass did not confirm. |

A downgraded verdict sets `provisional` and `downgraded_from`. The markdown report prints both.

## Eval

Hand-labeled claims from [MemPalace/mempalace#27](https://github.com/MemPalace/mempalace/issues/27) are in `eval/ground_truth/mempalace_issue_27.json`, pinned to commit `0808ad96c29d5acb9fd3b465025ea201711bd28d` on `develop`. That file records the issue's severity beside the mapped label. `mapping_is_coarse` is true when those are not the same kind of judgment. ClaimCheck has not scanned that repository, so there is no verdict score for it here.

`eval/ground_truth/tiny_repo.json` is the specification of `fixtures/tiny_repo`. Its commit field is `local`.

```bash
python eval/score_extraction.py \
  eval/ground_truth/mempalace_issue_27.json \
  path/to/extraction.json

python eval/score_verdicts.py \
  eval/ground_truth/tiny_repo.json \
  path/to/report.json
```

`score_verdicts.py` prints strict rows and coarse-mapping rows separately, with `issue_severity` beside `expected_label` and `predicted_label`.

## Results

No live model has been run in this repository, so there are no live results yet. `eval/run_live.py` runs extraction and a scan with the configured model, saves the raw assistant responses as a replay file, then runs `eval/score_extraction.py` and `eval/score_verdicts.py` and prints a table. Those scripts print the figures. This page does not copy them.

This is the command Kaung runs with his API key. Replace `<key>` with that key and `<model>` with the model name. With no key, the command exits and does not call a model.

```bash
export CLAIMCHECK_API_KEY="<key>"
export CLAIMCHECK_MODEL="<model>"
export CLAIMCHECK_BASE_URL="https://api.openai.com/v1"
python eval/run_live.py \
  fixtures/tiny_repo \
  eval/ground_truth/tiny_repo.json \
  --output-dir /tmp/claimcheck-live \
  --replay-out /tmp/claimcheck-live/replay.json
```

## Development

```bash
ruff check .
ruff format --check .
pytest
```

Tests do not use the network and do not need an API key. The GitHub Actions workflow runs those three commands on Python 3.10 and 3.12. That describes the workflow file. It is not a claim about a particular CI run.

See [CONTRIBUTING.md](CONTRIBUTING.md). Do not add a benchmark number to this README unless a script in this repository produces it and the README names that script.

## License

[MIT](LICENSE).
