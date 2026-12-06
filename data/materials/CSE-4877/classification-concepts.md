# Classification Concepts

Course: CSE-4877 Machine Learning and Data Mining | Chapter 5 | Topic id: classification-concepts

## Explanation

Classification is supervised learning with a categorical target: the model learns from labelled examples and predicts a class for a new case. Data is split into training, validation and test sets so evaluation uses unseen examples. Accuracy alone can mislead when classes are imbalanced.

## Worked example

A spam filter learns from labelled messages. If only 2% of messages are spam, a model that always says 'not spam' is 98% accurate but useless. Precision, recall and the confusion matrix tell the real story.

## Common mistakes

- Evaluating on the training set.
- Ignoring class imbalance.
- Treating a probability as a certainty.

## Practice ideas

1. Explain supervised versus unsupervised in one sentence.
2. Build a small confusion matrix by hand.
3. State why a hold-out set is needed.
