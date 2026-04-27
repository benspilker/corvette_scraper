# Output Schema

## CSV Columns

Final CSV files use this schema:

1. `part_number`
2. `variant_of`
3. `category_path`
4. `model_bucket`
5. `name`
6. `description`
7. `price`
8. `msrp`
9. `url`

## Field Notes

### `part_number`

- Required for export.
- Rows without a valid part number are skipped.
- Includes base and variant SKUs when discovered.

### `variant_of`

- Parent/base part number when row is a variant SKU.
- Empty for base part rows.

### `category_path`

- Breadcrumb text joined with ` > `.
- Example: `Home > C6 (05-13) > Wheels & Tires > ...`

### `model_bucket`

Inferred bucket from URL/category context:

- `C1` .. `C8`
- `Accessories`
- `Paragon`
- `Apparel`
- Empty if no reliable match

### `name`

- Product title from JSON-LD and/or DOM selectors.

### `description`

- Product description text, cleaned to single-spacing.

### `price` and `msrp`

- Numeric strings with symbols removed when possible.
- Can be blank when not available on page payload.
- `msrp` may be blank if no clear higher reference price is found.

### `url`

- Canonicalized product page URL.

## Output Files

### JSONL (`parts_full.jl` or merged shard JSONL)

- One JSON object per scraped item.
- Best for reprocessing and reproducible CSV rebuilds.

### Primary CSV (`parts_full.csv`)

- Built from JSONL.
- First dedupe pass keeps unique `part_number`.

### Dedup CSV (`parts_full_dedup.csv`)

- Second dedupe/merge pass:
  - Key priority: normalized `part_number`, else normalized `url`.
  - Merges rows by preferring longer `name`, `description`, and `category_path`.
  - Keeps `model_bucket` with longer non-empty token.

## Example Artifact

See:

- `example-run/example_inventory_sample.csv`
