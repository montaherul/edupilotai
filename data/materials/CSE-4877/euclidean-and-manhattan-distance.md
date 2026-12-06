# Euclidean and Manhattan Distance

Course: CSE-4877 Machine Learning and Data Mining | Chapter 2 | Topic id: euclidean-and-manhattan-distance

## Explanation

Euclidean distance is the square root of the sum of squared differences; Manhattan distance is the sum of absolute differences. Euclidean follows straight-line geometry, Manhattan follows axis-aligned city blocks. For high-dimensional or noisy data, Manhattan is often more robust.

## Worked example

For A(1,2) and B(4,6): Euclidean = sqrt(3^2 + 4^2) = 5; Manhattan = 3 + 4 = 7. With C(2,2), the distance matrix is d(A,B)=5, d(A,C)=1, d(B,C)=sqrt(17) about 4.12 (Euclidean); Manhattan gives 5, 1 and 6 respectively.

## Common mistakes

- Forgetting the square root in Euclidean distance.
- Squaring terms in Manhattan distance.
- Mixing the two measures inside one distance matrix.

## Practice ideas

1. Compute both distances for three 2D points.
2. Build the full 3x3 distance matrix.
3. Explain which measure a grid city would use.
