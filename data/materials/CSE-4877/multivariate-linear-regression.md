# Multivariate Linear Regression

Course: CSE-4877 Machine Learning and Data Mining | Chapter 4 | Topic id: multivariate-linear-regression

Chapter 4 context: data warehouse and OLAP.

## Explanation

Multiple linear regression models y = b0 + b1*x1 + b2*x2 + ... + e. Each coefficient is the expected change in y for a one-unit change in that predictor while the others are held fixed. Fitting chooses coefficients that minimise squared error, usually by solving the normal equations or by gradient descent.

## Worked example

Suppose y = 2 + 3*x1 - 1.5*x2. For x1 = 4 and x2 = 2, prediction = 2 + 12 - 3 = 11. Increasing x1 by 1 at fixed x2 adds 3; increasing x2 by 1 at fixed x1 subtracts 1.5.

## Common mistakes

- Reading a coefficient while another variable also changes.
- Forgetting the intercept in the prediction.
- Assuming a large coefficient always means a more important predictor when scales differ.

## Practice ideas

1. Predict three cases from a given equation.
2. Interpret each coefficient in one sentence.
3. Explain why standardised predictors help comparison.
