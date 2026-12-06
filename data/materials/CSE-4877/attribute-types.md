# Attribute Types

Course: CSE-4877 Machine Learning and Data Mining | Chapter 2 | Topic id: attribute-types

## Explanation

Attributes are nominal (names with no order), binary (two values), ordinal (ordered categories with uneven gaps) or numeric (interval or ratio, where differences and sometimes ratios are meaningful). They can also be discrete or continuous. The attribute type decides which statistics and which distance measure are valid.

## Worked example

For a student record: department is nominal, pass/fail is binary, grade letter is ordinal, and marks out of 100 are numeric. Averaging grade letters is meaningless; averaging marks is fine. Encoding A=4, B=3 creates a convenience, not a true unit.

## Common mistakes

- Treating ordinal codes as equally spaced numbers.
- Computing a mean of nominal values.
- Using Euclidean distance on mixed raw scales.

## Practice ideas

1. Classify ten attributes from a data set.
2. Explain why 1=small, 2=medium, 3=large is ordinal.
3. Choose a valid summary statistic for each type.
