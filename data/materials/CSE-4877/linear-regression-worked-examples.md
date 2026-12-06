# Linear Regression Worked Examples

Course: CSE-4877 Machine Learning and Data Mining | Chapter 3 | Topic id: linear-regression-worked-examples

## Explanation

Simple linear regression fits y = w*x + b by least squares, minimising the sum of squared errors. The slope is the covariance of x and y divided by the variance of x; the intercept makes the line pass through the means. Regression predicts a number, unlike classification which predicts a label.

## Worked example

For (1,2), (2,4), (3,5), (4,7): mean x = 2.5, mean y = 4.5. Sum of (x-mean)(y-mean) = 8, sum of (x-mean)^2 = 5, so w = 1.6 and b = 4.5 - 1.6*2.5 = 0.5. At x = 5 the prediction is 1.6*5 + 0.5 = 8.5.

## Common mistakes

- Swapping slope and intercept.
- Extrapolating far beyond the observed x range.
- Reading correlation as causation.

## Practice ideas

1. Repeat the worked example with one point changed.
2. Plot the data and the fitted line.
3. State why squaring the errors is convenient.
