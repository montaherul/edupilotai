# Bayes Classification

Course: CSE-4877 Machine Learning and Data Mining | Chapter 5 | Topic id: bayes-classification

## Explanation

Bayes classification picks the class with the largest posterior probability, computed with Bayes' theorem from a prior and a likelihood. With several independent attributes the naive Bayes version multiplies the likelihoods. Comparing unnormalised scores is enough to decide the class.

## Worked example

P(Yes)=0.6, P(No)=0.4, P(Sunny|Yes)=0.2, P(Sunny|No)=0.6. Unnormalised: Yes = 0.6*0.2 = 0.12, No = 0.4*0.6 = 0.24, so predict No. After normalising by 0.36 the posteriors are about 0.33 and 0.67.

## Common mistakes

- Ignoring the prior.
- Assuming independence without saying so.
- Forgetting to compare scores for the same evidence.

## Practice ideas

1. Repeat the example with a different prior.
2. Compute a posterior with two attributes.
3. Explain why zero likelihood needs smoothing.
