# Density-Based Clustering

Course: CSE-4877 Machine Learning and Data Mining | Chapter 7 | Topic id: density-based-clustering

## Explanation

DBSCAN groups points by density instead of distance to a centre. Parameters eps (neighbourhood radius) and minPts define core points, border points and noise. It finds arbitrarily shaped clusters and explicitly labels outliers, but it struggles when clusters have very different densities.

## Worked example

On a line with points 1, 2, 3, 4, 8, 9, 20 and eps=1.1, minPts=3, points 1-4 form a dense core cluster, 8-9 are a border pair, and 20 is noise. K-means would force all of them into k groups and mislabel 20.

## Common mistakes

- Setting eps without looking at a k-distance plot.
- Expecting border points to be core points.
- Using DBSCAN when densities differ widely.

## Practice ideas

1. Label core, border and noise in a small example.
2. Explain what minPts changes.
3. Compare DBSCAN with k-means on an outlier.
