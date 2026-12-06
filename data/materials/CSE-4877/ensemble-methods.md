# Ensemble Methods

Course: CSE-4877 Machine Learning and Data Mining | Chapter 6 | Topic id: ensemble-methods

## Explanation

An ensemble combines several models to reduce error. Bagging trains models on bootstrap samples and averages them to reduce variance; boosting trains sequentially, focusing on earlier mistakes, to reduce bias; random forests add random feature selection to bagged trees. Voting combines diverse classifiers.

## Worked example

Three classifiers vote A, A, B on a case; majority gives A. If one is far more accurate, weighted voting is safer. A forest of 100 deep trees usually beats a single deep tree because the averaged errors cancel.

## Common mistakes

- Assuming more models always help.
- Using strongly correlated base learners.
- Forgetting that boosting can overfit noisy labels.

## Practice ideas

1. Build a voting example with four classifiers.
2. Explain bagging versus boosting in two lines.
3. State why diversity matters.
