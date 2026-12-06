# Ch 3 — Data Preprocessing and Linear Regression (Midterm)

## Key explanation
- **Normalization (min-max, 0-1):** scales values to [0,1] using `x' = (x - min) / (max - min)`. Use when features have different scales.
- **Linear regression:** models relationship `y = b + m*x` (simple) by fitting a line that minimizes error.
- **Steps (simple linear regression):** compute means of x and y, deviations, slope `m = Σ((x-x̄)(y-ȳ)) / Σ((x-x̄)^2)`, intercept `b = ȳ - m*x̄`, predict `ŷ`, compute error/residual `e = y - ŷ`.

## Worked example (normalization + regression)

### Min-max normalization
Data: 10, 20, 30, 40. min=10, max=40.
- 10 -> (10-10)/(30)=0
- 20 -> (20-10)/(30)=0.333
- 30 -> (30-10)/(30)=0.667
- 40 -> (40-10)/(30)=1

### Linear regression
| x | y |
|---:|---:|
| 1 | 2 |
| 2 | 3 |
| 3 | 5 |
| 4 | 4 |

x̄=(1+2+3+4)/4=2.5, ȳ=(2+3+5+4)/4=3.5

| x | y | x-x̄ | y-ȳ | (x-x̄)(y-ȳ) | (x-x̄)^2 |
|---:|---:|---:|---:|---:|---:|
| 1 | 2 | -1.5 | -1.5 | 2.25 | 2.25 |
| 2 | 3 | -0.5 | -0.5 | 0.25 | 0.25 |
| 3 | 5 | 0.5 | 1.5 | 0.75 | 0.25 |
| 4 | 4 | 1.5 | 0.5 | 0.75 | 2.25 |
| | | | | Σ=4.0 | Σ=5.0 |

m = 4.0/5.0 = 0.8  
b = 3.5 - 0.8*2.5 = 1.5  
Model: **ŷ = 1.5 + 0.8x**

Prediction for x=5: ŷ=1.5+4=5.5

Errors: residuals are y-ŷ = [0.3, -0.1, 1.1, -0.7], MSE = (0.09+0.01+1.21+0.49)/4 = 0.45.

## Common mistakes
- Using max-min in denominator as 0 (when all values same) without handling.
- Swapping slope formula terms.
- Reporting prediction without showing residual/error when asked.

## Practice ideas
1. Normalize [5,10,15,20] to 0-1.
2. Fit a line for points (1,1),(2,2),(3,2),(4,3).
3. Compute residual and MSE for a given predicted value.