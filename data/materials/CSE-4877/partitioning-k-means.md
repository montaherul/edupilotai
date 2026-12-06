# Partitioning / k-means

Course: CSE-4877 Machine Learning and Data Mining | Chapter 7 | Topic id: partitioning-k-means

## Explanation

K-means partitions data into k clusters by alternating two steps: assign each point to the nearest centre, then move each centre to the mean of its assigned points. It minimises within-cluster sum of squares but can stop at a local minimum, so multiple initialisations are used.

## Worked example

One-dimensional points 1, 2, 8, 9 with initial centres 1 and 8. Assignment: {1,2} and {8,9}. New centres: 1.5 and 8.5. Error = (1-1.5)^2 + (2-1.5)^2 + (8-8.5)^2 + (9-8.5)^2 = 1.0; no point changes cluster, so it has converged.

## Common mistakes

- Choosing k without a check such as the elbow method.
- Running it once with a bad initialisation.
- Applying it to categorical attributes.

## Practice ideas

1. Run one more k-means iteration by hand.
2. Compute SSE for a different initialisation.
3. Explain what the elbow plot shows.
