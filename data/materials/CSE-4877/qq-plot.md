# QQ Plot

Course: CSE-4877 Machine Learning and Data Mining | Chapter 2 | Topic id: qq-plot

## Explanation

A quantile-quantile plot compares the sorted values of a sample with the quantiles of a reference distribution, usually the normal distribution. Points close to the straight reference line suggest the reference is plausible; systematic curves suggest skewness or heavy tails. It is a visual check, not a proof.

## Worked example

Twenty sample means are plotted against normal quantiles. The middle points lie on the line but both ends bend away, indicating heavier tails than normal. The analyst reports this before using a method that assumes normality.

## Common mistakes

- Claiming normality because most points are near the line.
- Using raw data when the theory concerns sample means.
- Ignoring a clear curved pattern.

## Practice ideas

1. Describe what an S-shaped QQ plot means.
2. Generate normal data and see the line shape.
3. State one action when tails deviate.
