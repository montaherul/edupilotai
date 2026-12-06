# Ch 2 — Getting to Know Your Data (Midterm)

## Key explanation
- **Attribute types:** Nominal (names/categories, no order, e.g., color), Ordinal (ordered categories, e.g., low/medium/high), Numeric/Interval-Ratio (measurable numbers).
- **Basic statistics:** mean, median, mode, variance, standard deviation.
- **Five-number summary:** Min, Q1, Median (Q2), Q3, Max.
- **Outliers:** values far from most data; often checked using IQR rule: outlier if < Q1 - 1.5*IQR or > Q3 + 1.5*IQR.
- **Histogram vs bar chart:** Histogram for numeric bins (continuous ranges), bar chart for categorical values.
- **QQ plot:** compares data distribution quantiles with a theoretical distribution (often normal).
- **Similarity and dissimilarity:** similarity measures how alike objects are; dissimilarity/distance measures how different.
- **Euclidean distance:** d(x,y)=sqrt(sum((xi-yi)^2)).
- **Manhattan distance:** d(x,y)=sum(|xi-yi|).

## Worked example (distance matrix)
Points: A(1,2), B(2,4), C(4,1)

**Euclidean distances:**
- d(A,B)=sqrt((1-2)^2+(2-4)^2)=sqrt(1+4)=sqrt(5)=2.236
- d(A,C)=sqrt((1-4)^2+(2-1)^2)=sqrt(9+1)=sqrt(10)=3.162
- d(B,C)=sqrt((2-4)^2+(4-1)^2)=sqrt(4+9)=sqrt(13)=3.606

|   | A | B | C |
|---|---:|---:|---:|
| A | 0 | 2.236 | 3.162 |
| B | 2.236 | 0 | 3.606 |
| C | 3.162 | 3.606 | 0 |

**Manhattan d(A,B)=|1-2|+|2-4|=1+2=3.**

## Common mistakes
- Using histogram and bar chart interchangeably.
- Forgetting to sort data before finding median/quartiles.
- Mixing up Euclidean (squared differences) and Manhattan (absolute differences).

## Practice ideas
1. Compute five-number summary for: 2, 5, 7, 8, 12, 13, 15.
2. Find Euclidean and Manhattan distance between (3,5) and (7,2).
3. Identify whether "student grade: A, B, C" is nominal or ordinal and why.