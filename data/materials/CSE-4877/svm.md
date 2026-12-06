# SVM

Course: CSE-4877 Machine Learning and Data Mining | Chapter 6 | Topic id: svm

## Explanation

A support vector machine chooses the separating hyperplane with the largest margin between classes. Only the nearest points, the support vectors, determine the boundary. A kernel such as the RBF maps data into a higher-dimensional space so a non-linear boundary becomes linear there.

## Worked example

Points (1,1) and (2,2) are class +; (0,0) and (-1,-1) are class -. A line midway between the closest pairs separates them with the widest gap. If a curved boundary is needed, an RBF kernel creates it without explicitly listing the new coordinates.

## Common mistakes

- Assuming every training point supports the boundary.
- Using a kernel without scaling features.
- Confusing margin with distance to the origin.

## Practice ideas

1. Sketch a maximum-margin line for four points.
2. State what changing C does.
3. Explain the kernel trick in one sentence.
