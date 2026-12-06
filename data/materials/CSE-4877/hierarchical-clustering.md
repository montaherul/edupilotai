# Hierarchical Clustering

Course: CSE-4877 Machine Learning and Data Mining | Chapter 7 | Topic id: hierarchical-clustering

## Explanation

Hierarchical clustering builds a tree of nested groups without choosing k in advance. Agglomerative methods start with one point per cluster and repeatedly merge the closest pair; divisive methods split from the top. Single, complete and average linkage define 'closest' differently, and a dendrogram shows the merge history.

## Worked example

With points at 1, 2, 5, 9 and single linkage, merge 1 and 2 first (gap 1), then 5 (gap 3), then 9 (gap 4). Cutting the dendrogram at a gap of 2 gives two clusters: {1,2} and {5,9}. Complete linkage would join {1,2} with 5 at gap 4 instead.

## Common mistakes

- Cutting a dendrogram without explaining the cut.
- Forgetting that linkage changes the tree.
- Assuming hierarchical methods scale like k-means.

## Practice ideas

1. Draw a dendrogram for four points.
2. Compare single and complete linkage.
3. State one advantage over k-means.
