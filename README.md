# KPL Draft Predictor

An interactive dashboard that predicts what a professional team might do next in the King Pro League (KPL) draft for *Honor of Kings*. Given the bans and picks revealed so far, it ranks up to eight legal next actions and shows the evidence behind each suggestion.

![KPL Draft Predictor showing an active red-side double pick and ranked hero pairs](docs/media/dashboard-double-pick.png)

*The red side must choose two heroes in this turn. The center panel shows available heroes. The right panel ranks complete pairs and lets the user inspect the evidence for each recommendation.*

## What problem does it solve?

During a draft, each team acts on an incomplete picture. Earlier picks and bans affect what is legal now, and hero usage in earlier games affects later games in the same series. The project asks a concrete question: **Can we use information available at this point in the draft to predict the next action a professional team will actually submit?**

The dashboard covers bans, single picks, and double picks in regular drafts. In a double-pick turn, it predicts a pair such as **Xiao Qiao + Zhong Kui**. Either order represents the same action. A list containing Xiao Qiao in one pair and Zhong Kui in another still misses the actual submission unless the two appear together.

## What can I do in the dashboard?

1. **Set up a series.** Select both teams, the series format, and the five starters on each side.
2. **Enter the public draft.** Record the heroes already banned or selected. The dashboard tracks the active side, the current turn, and hero usage across games.
3. **Inspect the predictions.** See up to eight ranked actions and open a candidate to view its supporting evidence. The dashboard shows the active model and the historical cutoff used for the ranking.
4. **Try or record the next action.** Fill in a suggested pair or select two heroes manually, then confirm both together. Continue through the draft or export the record for review.

## How does it work?

| Step | What the system does |
| --- | --- |
| Build the current draft state | Read the acting side, stage, confirmed lineups, earlier draft actions, and heroes used in previous games. |
| Generate legal actions | Apply the selected rule profile. A ban or single pick produces one hero per candidate. A double pick produces an unordered pair. |
| Rank the candidates | Use historical hero usage, team tendencies, player records, and pair co-occurrence. The research configurations also support separate CatBoost rerankers for bans and double picks. |
| Explain and evaluate | Display the ranked list with its supporting evidence. Compare the list against the actual submission in a replay. |

The double-pick analysis distinguishes two ways to miss. The actual pair may fall outside the model’s candidate pool, or it may enter the pool and still finish below eighth. This distinction shows whether the next improvement should focus on finding better candidates or ranking the existing candidates more accurately.

## How well does it predict?

**2026 Annual Finals replay.** The retrospective replay includes **54 series, 236 regular-draft games, and 4,012 actions**. The comparison keeps the learned parameters fixed and changes the history available to the model. Each series receives equal weight.

| Top-8 measure | Fixed history | Updated history |
| --- | ---: | ---: |
| All draft actions | 65.54% | 69.10% |
| Bans | 71.67% | 74.58% |
| Single picks | 73.54% | 77.08% |
| Exact double picks | 34.43% | 40.24% |

**Historical double-pick experiment.** On 552 double-pick turns with the same candidate lists, multiplying individual hero scores achieved **21.05%** exact-pair Top-8. Scoring pairs jointly reached **42.33%**, and CatBoost residual reranking reached **46.51%**. This experiment uses historical development folds. The Annual Finals table above uses a separate replay cohort and configuration.

Top-8 is the share of observed submissions that appear in the first eight candidates. These results describe replay performance under the recorded inputs. The project supports regular drafts and excludes the special blind-pick decider.

## Run the project locally

Use Python 3.11 on Windows. From the repository root, run these commands in PowerShell.

```powershell
py -3.11 -m venv .venv-bp
.\.venv-bp\Scripts\python.exe -m pip install -r requirements-bp.txt
.\.venv-bp\Scripts\python.exe -X utf8 bp_server_v8_11.py
```

Open [the local dashboard](http://127.0.0.1:8765/kpl_bp_strategy.html). Choose the teams and starting lineups, then start the draft. The **Use Thesis Configuration** control selects the rule profile and model configuration used for the updated-history replay.

To reproduce the Annual Finals scores from the saved predictions and observed actions, run:

```powershell
.\.venv-bp\Scripts\python.exe -X utf8 scripts/rescore_annual_finals.py
```

## Where to find things

| Path | Purpose |
| --- | --- |
| [site/](site/) | Dashboard interface and assets |
| [bp_server_v8_11.py](bp_server_v8_11.py) | Local server entry point |
| [KPL BP engine](outputs/kpl-bp-system/src/kpl_bp/) | Draft rules, candidate generation, and ranking |
| [config/](config/) and [models/](models/) | Configuration and trained model files |
| [scripts/rescore_annual_finals.py](scripts/rescore_annual_finals.py) | Replay scoring from saved predictions |
| [Annual Finals results](outputs/bp-research-20261109/annual-finals-through-final/comparison.json) | Reported replay metrics and counts |

The repository includes the code, model files, and data required for the packaged dashboard and replay scoring. The complete training archive is maintained separately.
