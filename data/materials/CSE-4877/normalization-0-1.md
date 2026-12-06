# Normalization (0-1)

Course: CSE-4877 Machine Learning and Data Mining | Chapter 3 | Topic id: normalization-0-1

## Explanation

Min-max normalization maps a value x to (x - min) / (max - min), placing every attribute in [0, 1]. It is essential when attributes have different units, otherwise a large-scale attribute dominates distance or gradient-based learning. Keep the min and max from training data and reuse them on new data.

## Worked example

Marks range from 50 to 90. A mark of 65 becomes (65-50)/(90-50) = 15/40 = 0.375. A mark of 90 becomes 1 and 50 becomes 0. If a later student scores 95 and you re-fit the range, earlier stored values no longer mean the same thing.

## Common mistakes

- Fitting the range again on test data.
- Dividing by zero when min equals max.
- Assuming normalization changes the ordering (it does not).

## Practice ideas

1. Normalize five values by hand.
2. Explain what happens when a new value exceeds the stored max.
3. Compare min-max with z-score scaling.
