# Error Calculation

Course: CSE-4877 Machine Learning and Data Mining | Chapter 3 | Topic id: error-calculation

## Explanation

MAE is the mean of absolute errors, MSE the mean of squared errors and RMSE the square root of MSE. MSE and RMSE punish large mistakes more heavily; MAE is easier to explain. Always compare an error with a simple baseline such as predicting the mean.

## Worked example

Actual 2, 5, 8 versus predicted 3, 5, 7 gives errors 1, 0, -1. MAE = 2/3 about 0.667; MSE = (1+0+1)/3 about 0.667; RMSE = sqrt(0.667) about 0.816. A baseline that always predicts the mean 5 has MAE = 2, so the model helps on this tiny sample.

## Common mistakes

- Forgetting to take the square root for RMSE.
- Reporting MAE and MSE as the same quantity.
- Comparing errors from different data sets without a baseline.

## Practice ideas

1. Compute all three measures for four predictions.
2. Show which measure changes most when one error doubles.
3. Explain why RMSE has the same unit as y.
