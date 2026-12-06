# Outliers

Course: CSE-4877 Machine Learning and Data Mining | Chapter 2 | Topic id: outliers

## Explanation

An outlier is an observation far from the rest. Two simple detectors are the IQR rule (below Q1 - 1.5*IQR or above Q3 + 1.5*IQR) and the z-score (|z| > 3). An outlier may be a genuine rare event, a measurement error or a new behaviour; investigate before deleting it.

## Worked example

For 10, 11, 12, 12, 13, 14, 100: Q1 = 11, Q3 = 14, IQR = 3, upper fence = 14 + 4.5 = 18.5. The value 100 is flagged. It might be a data-entry error, so it is checked, not silently dropped.

## Common mistakes

- Deleting every flagged point automatically.
- Using a z-score when the mean is already distorted.
- Calling an outlier a mistake without evidence.

## Practice ideas

1. Apply the IQR rule to a small sample.
2. Compute a z-score for the same point.
3. Write two possible explanations for one outlier.
