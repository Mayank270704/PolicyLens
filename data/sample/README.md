# Sample data

`demo_policy_comments.csv` holds **synthetic** comments written for the reviewer-dashboard demo
(`python scripts/run_demo.py`). They respond to a fictional "Northvale Draft Active Travel Plan". No real person,
consultation or dataset is represented, and none of these rows may be used as training or evaluation data.

- `source_dataset` is always `synthetic_demo`.
- Three rows repeat earlier text verbatim to show duplicate merging (`multiplicity`).
- One row carries made-up contact details (a reserved `example.com` address and an Ofcom drama-range phone
  number) to show PII redaction in the dashboard.
