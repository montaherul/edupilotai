# Lazy Learners / k-NN

Course: CSE-4877 Machine Learning and Data Mining | Chapter 6 | Topic id: lazy-learners-k-nn

## Explanation

A lazy learner stores the training examples and does little work until a query arrives. k-nearest neighbours finds the k closest stored points and returns the majority class (or an averaged value for regression). The choice of k and the distance measure control the result.

## Worked example

Query (2,2) with k=3. Distances: to (1,2)=1 label A, to (3,3)=1.414 label A, to (2,4)=2 label B. Majority is A. With k=1 the same answer comes from the single closest neighbour, but it is less stable.

## Common mistakes

- Choosing k without validation.
- Using a raw distance on unscaled attributes.
- Forgetting to handle ties.

## Practice ideas

1. Classify a new point with k=3 and k=5.
2. Observe what an outlier neighbour changes.
3. State one advantage of lazy learning.
