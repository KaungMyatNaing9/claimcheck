#!/usr/bin/env python3
"""Run extract and scan with the configured model, save a replay, and print scores.

Requires CLAIMCHECK_API_KEY or OPENAI_API_KEY. With no key, the process exits
with a message and does not call a model. The printed figures come from
eval/score_extraction.py and eval/score_verdicts.py.
"""

from claimcheck.live_eval import main

if __name__ == "__main__":
    raise SystemExit(main())
