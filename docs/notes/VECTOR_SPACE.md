# Vector space for the department

Code: `analysis/vector_space.py`. Results: `docs/data/vectors/evaluation.json` and [vector-space.html](../vector-space.html).

## Proposal
Facets, each embedded on its own (distinct values once), concatenated after L2 normalisation and scaling by the
square root of the weight, so cosine = weighted mean of facet cosines; missing facets are zero.

| Facet | Fields | Encoder | Weight |
|---|---|---|---|
| what | objectName + classification | sentence embedding | 0.22 |
| subject | title's own words + tags | sentence embedding | 0.20 |
| material | medium | sentence embedding | 0.14 |
| culture | culture | sentence embedding | 0.14 |
| period | period + objectDate | sentence embedding | 0.10 |
| maker | artistPrefix + artistDisplayName | sentence embedding | 0.08 |
| time | objectBeginDate, objectEndDate | 64 Gaussian bumps, −7000..700 | 0.12 |

Outside the space: identifiers (exact matching), authority URLs (graph edges), images (own CLIP space, joined at
object level), credit line and accession year (acquisition, not content).

## Tests
Counterfactual recovery: hide a field (remove its facet, or drop it from the sentence for the baseline) and ask the
10 nearest neighbours to recover it — majority classification, culture, period; share of neighbours by the same
maker. Spaces compared: one sentence per object (MiniLM), faceted with all-MiniLM-L6-v2, faceted with
bge-small-en-v1.5. Ablation: share of the 10 nearest neighbours that change when one facet is removed.

## Next steps
CLIP image facet; AAT concepts with their broader terms in place of free text; a domain model fine-tuned on pairs
the department already confirms (same maker, joined fragments, same lot).

## Results (2026-12-08, 22,979 objects, 3,000 query objects per test)
| Space | Classification | Culture | Period | Same maker in top 10 |
|---|---|---|---|---|
| One sentence per object (MiniLM) | 96.4% | 82.1% | 46.3% | 3.9% |
| Faceted, all-MiniLM-L6-v2 | 94.6% | 85.4% | 63.1% | 6.5% |
| Faceted, bge-small-en-v1.5 | 94.1% | 86.1% | 66.4% | 6.9% |

The classification test is harder for the faceted spaces (the whole "what" facet, object name included, is removed).
Facet ablation (share of the 10 nearest neighbours that change when the facet is removed): maker 35%, what 33%,
period 33%, subject 25%, time 17%, culture 11%, material 10%. **Recommendation**: the faceted space with
bge-small-en-v1.5; keep the maker as an exact facet (content cannot recover it); next, the image facet.
