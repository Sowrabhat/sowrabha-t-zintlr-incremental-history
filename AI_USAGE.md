# AI Usage

## Tools used

I used ChatGPT and OpenAI Codex to help with:

- Understanding the assignment requirements.
- Designing the incremental loading and SCD Type 2 logic.
- Generating and explaining Python implementation code.
- Writing unit tests and identifying edge cases.
- Analysing data quality and measuring performance.
- Preparing documentation and troubleshooting Git commands.

## One issue identified and corrected

An earlier AI-generated implementation relied on Python's
default JSON decoder, which accepts non-standard numeric
values such as NaN.

While testing malformed input, the decoder accepted an
event containing NaN as valid JSON. This could produce
incorrect validation counts.

The implementation was corrected by using the
parse_constant parameter in json.loads() with a custom
reject_constant function that raises ValueError.

The loader now counts these records as malformed and
continues processing the remaining records.