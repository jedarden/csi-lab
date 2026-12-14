# Offline evaluation oracle

This original tool scores supplied class labels and coordinates against independent
truth. It does not derive positions from CSI, verify physical provenance, or prove
that the data were held out. No sensing model is implemented by this command.

## Synthetic example

```bash
python3 -m csi_lab evaluate --truth examples/evaluation-truth.synthetic.jsonl --predictions examples/evaluation-predictions.synthetic.jsonl
```

The example has three invented truth opportunities and omits the pet prediction.
It therefore reports classification accuracy 2/3, location coverage 1/2, and one
missing prediction. The small error of the supplied person coordinate does not
erase the missing pet. These are software checks, not physical sensing results.

The equivalent standalone command is `python3 -m csi_lab.evaluate` with the same
arguments. Redirect JSON stdout to an ignored local report file to retain it.

## JSONL contract

Each line is one object. Both files require nonempty string `session` and `sample_id`
and a Boolean `synthetic` field. All rows must agree on `synthetic`. Join keys are
exact `(session, sample_id)` pairs; duplicates and unmatched prediction keys fail.
An empty prediction file is valid abstention; empty truth is an error.

Truth classes are `empty`, `person`, and `large_pet`. Occupied truth requires
`position_m: [x, y, z]`, finite numbers in meters in one declared calibrated frame.
Empty truth has null or omitted position. Boolean and nonfinite coordinates fail.
The physical point and annotation uncertainty must be defined by the recording
protocol; the scorer cannot reconstruct them from these fields.

Prediction `status` describes positional availability:

| status | class | position_m |
| --- | --- | --- |
| `located` | `person`, `large_pet`, or `unknown` | finite `[x,y,z]` |
| `unknown` | any class | null or omitted |
| `stale` | `unknown` | null or omitted |

An `empty` prediction can classify empty truth correctly while having no position.
A person/pet classification can also remain valid while its position is unknown;
this lowers location coverage without discarding the class result.
An unknown class can have a located position; classification and localization are
scored separately. Contradictory status/class/coordinate combinations fail.

## Metrics and limitations

Overall and per-session reports include:

- All truth opportunities in classification denominators; missing/stale predictions
  count as unknown. Confusion matrices, per-class support/F1, macro F1 and its class
  count prevent absent classes from masquerading as a complete validation set.
- Occupied location coverage over **all** occupied opportunities. Conditional 3D
  p50/p90/RMSE and each axis's absolute p50/p90 describe only located opportunities;
  they must be read with coverage and class performance.
- Person/pet classifications or located positions on empty truth as false positives,
  with an explicit empty-truth denominator. This is a per-opportunity rate, not false
  tracks per hour.
- Unknown, missing and stale counts, with denominators. Unavailable errors are null,
  not zero. Quantiles use sorted linear interpolation at index `(n-1)*p`.

`synthetic: false` yields `evidence_kind: declared_hardware`, not verified hardware.
Recorded provenance, independent labels, frozen splits and acquisition history must
be reviewed separately. The current schema handles one truth opportunity per key;
multitrack association, confidence calibration, timestamp alignment, latency,
split-leakage checks and automatic release gates remain future work.
