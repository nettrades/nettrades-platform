# Good Answer -> Fine-Tuning Loop

> **Status (ADR-039).** This page describes the **Odoo prototype** of the
> expert loop (`nettrades_self_improving`, `nettrades_data_collection`,
> `nettrades_good_answer`, `nettrades_ask_someone`). The loop is **core** to
> NETTRADES, but the prototype no longer runs. It is being rebuilt on the
> Coordinator:
> - **M3:** review, done: [Questions to experts](expert-review.md);
> - **M4:** datasets, LoRA fine-tuning and an **evaluation gate**;
> - **M6:** outside experts through the HUB.
>
> What trains a model today is [a command](../user/train-a-model.md) with a
> file of examples (`scripts/train.py`, #945). It isn't connected with the
> rest yet.
>
> Under the new design, a fine-tuned model is promoted only after passing
> the evaluation gate, as a new named version that can be rolled back, and
> an organisation's data trains only its own models unless it opts in. See
> ADR-039 in `DECISIONS.md` and §10a of
> [architecture.md](architecture.md#10a-the-expert-loop-adr-039).

This document provides a comprehensive overview of the NETTRADES.AI platform architecture.

---

## Good Answer -> Fine-Tuning Loop

```mermaid
graph LR
    Vote[(good_answer_vote)] --> Collector[Data Collector cron]
    Collector --> Exporter[Exporter to JSONL]
    Exporter --> Launcher[Direct LangGraph call]
    Launcher --> TrainingJob[NVIDIA Dynamo Training Job]
    TrainingJob --> Unsloth[Unsloth single GPU]
    TrainingJob --> Axolotl[Axolotl FSDP2 multi-GPU]
    Unsloth --> FineTuned[Fine-tuned model]
    Axolotl --> FineTuned
    FineTuned --> ProviderModel[llm.provider in Odoo]
    ProviderModel --> Field[(nettrades.field)]

```


### Pipeline Stages

#### 1. Data Collection

The `nettrades_good_answer` module collects:

* **Good Answer votes** – users mark responses as helpful

* **Votes** – positive and negative feedback

* **Quality scores** – calculated by the LLM-as-Judge

#### 2. Data Export

The Odoo cron job `_cron_trigger_finetune()`:

* Exports "Good Answer" pairs to JSONL format

* Stores the raw data in the `ft_dataset` table

* Passes through the Data-Juicer pipeline (quality filtering)

* Applies DEITA scoring (LLM-as-Judge)

#### 3. Training

The training job runs on NVIDIA Dynamo using:

* **Unsloth** – Single GPU fine-tuning with QLoRA

* **Axolotl** – Multi-GPU fine-tuning with FSDP2

#### 4. Deployment

The fine-tuned model is:

* Deployed to NVIDIA Dynamo

* Registered in Odoo's `llm.provider` model

* Made available to LangGraph agents

* Associated with the professional field (`nettrades.field`)

### Training Triggers

Training is triggered when:

* `THRESHOLD_EPISODES` is reached (default: 50)

* `THRESHOLD_QUALITY` is met (default: 7.0)

* Manual trigger via Odoo UI

### Configuration

| Setting | Default | Description |
|---------|-------------|-------------|
| `THRESHOLD_EPISODES` |  50 | Number of episodes to trigger training  |
| `THRESHOLD_QUALITY` | 7.0  |  Minimum quality score (0-10) |
| `FINE_TUNE_MODEL` |  deepseek-1.5b | Base model to fine-tune  |
| `FINE_TUNE_METHOD` |  unsloth |  Training method (unsloth/axolotl) |

		
		
		
		