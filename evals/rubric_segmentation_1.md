# Segmentation Image Evaluation Rubric

Compare the first image (ground truth) with the second image (segmentation result). Judge only visible segmentation quality. Inspect the entire image systematically, including every border and corner; do not let correct global appearance outweigh conspicuous local failures.

## Criteria

1. **Structural integrity:** Does the result capture the ground-truth connectivity of lattice struts?
2. **False positives and negatives:** Identify extra foreground/noise and missing or broken struts.
3. **Topology:** Are lattice junctions and their connections preserved?
4. **Noise and artifacts:** Are there speckles, holes, border artifacts, or structures absent from the ground truth?

## Score

- **5:** Visually identical to ground truth; no missing structures or false positives.
- **4:** Excellent; only very minor local differences.
- **3:** Main topology is correct, but there is noticeable noise or some thin struts are missing.
- **2:** Fair; significant differences such as large missing regions or substantial extra foreground.
- **1:** Major structural failure or excessive noise.
- **0:** Blank, unrelated, or unusable output.

## Mandatory score caps

- Cap the score at **3** when one or more complete lattice cells/regions are visibly absent, or when several struts that should connect are missing or disconnected.
- Cap the score at **2** when missing regions are extensive or materially break the global lattice topology.
- A score of **4** is allowed only when discrepancies are genuinely minor and do not remove a complete cell, junction, or connection.

Return only valid JSON with exactly these keys:

```json
{"reasoning": "Concise evidence covering all four criteria, explicitly including missing cells and disconnected struts.", "score": 0}
```

The score must be an integer from 0 through 5. Do not wrap the final JSON in a Markdown code fence.
