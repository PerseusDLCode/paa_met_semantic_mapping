# Field survey (API snapshot of 2026-12-05, 22,979 records)

Computed by `analysis/field_survey.py`; full figures in `docs/data/fields/survey.json` and on [fields.html](../fields.html).
The snapshot holds 22,979 of the department's 33,629 objects; the monthly harvest completes it, and the Action
recomputes the survey after each harvest.

## Candidate fields for semantic mapping
| Role | Fields | Use |
|---|---|---|
| Core | title (own words only), objectName, classification, medium, culture (95%), period (84%) | in every object vector |
| Supporting | tags (23%), artistDisplayName / artistRole / artistPrefix (7%), constituents (7%) | embedded when present, never a penalty when absent |
| Structured | objectBeginDate, objectEndDate, objectDate (86%), dimensions, measurements, accessionYear | numbers beside the vector (time bank), size for joins |
| Exact | objectID, accessionNumber | exact matching across sources, never embedded |
| Link | artistULAN_URL (6%), artistWikidata_URL (5%), objectWikidata_URL (32%), tag AAT and Wikidata URLs | graph edges |
| Image | primaryImage (85%), additionalImages (45%) | separate CLIP space, joined at object level |
| Acquisition | creditLine | provenance hint, kept out of the content vector |

## Findings
- **Titles are often generated**: 45% (10,232) only repeat medium and object name ("Terracotta fragment of a kylix").
  The vector space uses the title's own words, what remains after removing medium and object name.
- **Geography is absent**: the ten geography fields (city, region, excavation, locus…) are empty for every object.
- **Documentation is shallow and uniform**: 13 descriptive fields can be filled; most objects have 8 (13,330).
  40 distinct profiles; the commonest (13,143 objects) is title, object name, classification, medium, culture,
  period, date, credit line.
- **Makers and subjects travel together**: half of the objects with a maker also have subject tags (49%), against
  a quarter overall. Attributed vases are the most richly documented records.
- **Depth by acquisition**: objects acquired in the 1950s–1980s are documented most fully (9.2–9.9 fields); the
  1870s Cesnola material (7.8) and the 2010s accessions of study collections (8.2) least.
