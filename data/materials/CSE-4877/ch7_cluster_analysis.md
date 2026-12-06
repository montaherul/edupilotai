# Ch 7 — Cluster Analysis (Final)

## Key explanation
- **Clustering:** unsupervised grouping of similar objects; no class labels.
- **Partitioning methods:** k-means, k-medoids. K-means: choose k, assign points to nearest centroid, recompute centroids, repeat until stable.
- **Hierarchical clustering:** agglomerative (bottom-up merge) or divisive (top-down split); dendrogram shows merges.
- **Density-based (DBSCAN):** clusters dense regions. Parameters: eps (radius), MinPts. Point types: core, border, noise.

## Worked example (k-means, 1 iteration)
Points: P1(1,1), P2(1,2), P3(2,1), P4(5,4), P5(6,4), P6(6,5), k=2.  
Initial centroids: C1=P1(1,1), C2=P4(5,4).

Distances to C1,C2:
- P1: 0, 5 -> C1
- P2: 1, 4.47 -> C1
- P3: 1, 4.24 -> C1
- P4: 5, 0 -> C2
- P5: 5.83, 1 -> C2
- P6: 6.40, 1.41 -> C2

New C1 = mean(P1,P2,P3)=((1+1+2)/3,(1+2+1)/3)=**(1.33,1.33)**  
New C2 = mean(P4,P5,P6)=((5+6+6)/3,(4+4+5)/3)=**(5.67,4.33)**

## Common mistakes
- Forgetting to update centroids after assignment.
- Choosing k without justification/elbow intuition.
- Confusing k-means (centroid/mean) with k-medoids (actual point).

## Practice ideas
1. Run one k-means iteration on a small 2D dataset.
2. Explain when DBSCAN is better than k-means.
3. Draw/describe a dendrogram merge step.