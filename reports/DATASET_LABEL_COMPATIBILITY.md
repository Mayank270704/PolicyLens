# Dataset label compatibility

Which external labels can stand in for PolicyLens labels, and which cannot. Counts are from
[external_dataset_audit_stats.json](external_dataset_audit_stats.json) (version `external_audit_v1`, 2026-12-20).

**Result:** the three datasets can supply Support and Oppose examples, with caveats. None supplies Neutral or Unclear.
Those two classes still need human annotation under the PolicyLens codebook
([STANCE_CODEBOOK_v2.md](../docs/annotation/STANCE_CODEBOOK_v2.md)).

## Mapping applied

| Source label | PolicyLens label | SemEval-2016 | Hinglish | X-Stance |
|---|---|---:|---:|---:|
| FAVOR | Support | 1,205 | 964 | 34,001 |
| AGAINST | Oppose | 2,409 | 647 | 33,270 |
| NONE | *none (null)* | 1,256 | 1,934 | not used |
| – | Neutral | 0 | 0 | 0 |
| – | Unclear | 0 | 0 | 0 |

The original label is always kept. The mapping is in [labels.py](../ml/external_datasets/labels.py).

## Why NONE is not mapped

PolicyLens separates three situations:

- **Neutral:** on topic, no verdict.
- **Unclear:** a verdict is there, but its direction cannot be settled.
- **Excluded:** off topic or unusable.

NONE mixes these.

- **SemEval-2016.** The extra annotation shows what the NONE tweets talk about. Of 1,256, 1,023 (81%) express an opinion
  about something *other* than the target, 221 about no one, and 12 about the target. Most are closer to off topic than
  to Neutral.
- **Hinglish.** Neither the README nor the paper defines the labels, so what NONE covers is unknown. It is also the
  largest class (1,934 of 3,545, 55%), so a wrong mapping would dominate training.
- **X-Stance.** There is no third label. The task is binary and stays binary.

NONE can still serve as its own class in an experiment run on that dataset's own label scheme.

## Caveats on Support and Oppose

| Dataset | How the label was made | Difference from the PolicyLens codebook |
|---|---|---|
| SemEval-2016 | Annotators judged stance, including stance inferred from opinions about other people or things | The codebook makes merely inferable stance Neutral. 762 of the 3,614 FAVOR/AGAINST tweets (21%) do not express their opinion towards the target itself |
| Hinglish | Fluent annotators, reported agreement κ = 0.82; definitions not published | Unknown. Criticism of how the policy was carried out may be labelled AGAINST; the codebook says criticism alone is not opposition |
| X-Stance | Candidates' own questionnaire answers, not a reading of the comment | The comment may not show the stance on its own. 51 groups of identical comments on the same question carry different labels |

For a closer match with SemEval, use only FAVOR/AGAINST records whose `source_metadata.opinion_towards` is `TARGET`:
2,852 records over all splits (1,141 FAVOR, 1,711 AGAINST). Whether this helps is untested.

## Sentiment is not stance

Only SemEval has sentiment labels, and they show why one cannot replace the other:

| | Positive | Negative | Neither |
|---|---:|---:|---:|
| FAVOR | 485 | 623 | 97 |
| AGAINST | 673 | 1,665 | 71 |
| NONE | 366 | 746 | 144 |

More than half of the FAVOR tweets (52%) are negative in tone, and 28% of the AGAINST tweets are positive. POSITIVE and
NEGATIVE map to Positive and Negative. NEITHER (312) stays null, because the source does not define it as neutral.
Hinglish and X-Stance have no sentiment labels, and none were generated.

## Language and target coverage

| | SemEval-2016 | Hinglish | X-Stance |
|---|---|---|---|
| Language | Not stated in the files; Latin script only | Hindi and Hindi-English mixed, in Latin letters | German 48,612, French 17,213, Italian 1,446 |
| Targets | 6, mostly US political topics | 1 (demonetisation) | 194 Swiss policy questions |
| Text type | Tweets | Tweets | Candidates' comments |

None covers Hindi in Devanagari, Indian languages other than Hindi, or formal responses to a government consultation. A good
score on these datasets is therefore not evidence of quality on PolicyLens's own comments.

## What would close the gap

1. Human-labelled Neutral and Unclear examples from Indian policy comments, under codebook v2, with two annotators and
   adjudication.
2. If Hinglish NONE is to be used as Neutral: re-annotate those records under the codebook, starting with a sample.
3. A small sample of FAVOR/AGAINST records from SemEval and Hinglish re-labelled under the codebook, to measure how far
   the definitions agree.
