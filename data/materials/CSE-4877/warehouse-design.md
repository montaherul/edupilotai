# Warehouse Design

Course: CSE-4877 Machine Learning and Data Mining | Chapter 4 | Topic id: warehouse-design

Chapter 4 context: data warehouse and OLAP.

## Explanation

Star schema places one fact table at the centre linked directly to dimension tables; snowflake normalises dimensions into further tables. Star schemas are simpler and usually faster for common queries; snowflake saves space at the cost of more joins. Slowly changing dimensions record how descriptive attributes change over time.

## Worked example

A product moves from category A to B in June. A Type 2 dimension keeps two rows for the product with valid_from and valid_to dates, so old sales still join to category A. Overwriting the single row would silently rewrite history.

## Common mistakes

- Snowflaking every dimension by habit.
- Overwriting dimension history.
- Choosing keys that change when descriptions change.

## Practice ideas

1. Draw a star schema for a small sales case.
2. State when a snowflake is worth the joins.
3. Explain Type 1 versus Type 2 dimension handling.
