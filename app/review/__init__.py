"""Transcript review (RR-78 part 1): transcript export and the weekly random verification sample.

* ``app.review.masking``: phone masking, link and key scrubbing, formula-safe CSV cells.
* ``app.review.transcripts``: read-only export per renewal or per date range, JSON or CSV.
* ``app.review.sampling``: the stratified, seeded weekly sample and its review worksheet.

Everything here reads the main tables and never writes to them. The approved answer library
(RR-78 part 2) is not built here.
"""
