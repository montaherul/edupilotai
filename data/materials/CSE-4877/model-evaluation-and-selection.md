# Model Evaluation and Selection

Course: CSE-4877 Machine Learning and Data Mining | Chapter 5 | Topic id: model-evaluation-and-selection

## Explanation

Evaluation uses a held-out test set or k-fold cross-validation. A confusion matrix records true/false positives and negatives; precision = TP/(TP+FP), recall = TP/(TP+FN), and F1 is their harmonic mean. Select a model by validation performance, then report once on the test set.

## Worked example

A classifier reports TP=30, FP=10, FN=5. Precision = 30/40 = 0.75; recall = 30/35 about 0.857; F1 = 2*0.75*0.857/(0.75+0.857) about 0.80. If the cost of a missed case is high, recall matters more than precision.

## Common mistakes

- Tuning on the test set.
- Reporting only accuracy on an imbalanced problem.
- Forgetting the cost context when choosing a threshold.

## Practice ideas

1. Compute all metrics from a small confusion matrix.
2. Explain cross-validation in three steps.
3. Choose a metric for a fraud detector and justify it.
