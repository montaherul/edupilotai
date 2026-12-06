# Similarity and Dissimilarity

Course: CSE-4877 Machine Learning and Data Mining | Chapter 2 | Topic id: similarity-and-dissimilarity

## Explanation

Similarity is a number that is larger when objects are more alike; dissimilarity (often a distance) is smaller when they are more alike. A useful distance is non-negative, symmetric, zero only for identical objects and obeys the triangle inequality. Transforming or scaling attributes changes the measure and therefore the clusters.

## Worked example

Two students with marks (80, 70) and (82, 69) are more similar than either is to (20, 30). If attendance is measured in percent and marks in thousands, scaling is required or attendance will be ignored.

## Common mistakes

- Using raw units with very different ranges.
- Assuming any arbitrary formula is a metric.
- Confusing high distance with high similarity.

## Practice ideas

1. Check the four metric properties for Manhattan distance.
2. Compute similarity as 1/(1+distance).
3. Explain why scaling changes neighbours.
