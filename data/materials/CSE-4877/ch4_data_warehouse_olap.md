# Ch 4 — Data Warehouse and OLAP (Final)

## Key explanation
- **Data warehouse:** a subject-oriented, integrated, time-variant, non-volatile collection of data for decision support.
- **Data cube:** multidimensional view of data (dimensions like time, location, product; measures like sales).
- **OLAP operations:**
  - **Roll-up:** aggregate (city -> country).
  - **Drill-down:** more detail (year -> quarter -> month).
  - **Slice:** select one dimension value (time = 2026).
  - **Dice:** select subcube on multiple dimensions.
  - **Pivot:** rotate view.
- **Warehouse design/usage:** schema (star/snowflake), ETL, OLAP analysis, reporting.
- **Multivariate linear regression:** `y = b0 + b1*x1 + b2*x2 + ... + bk*xk`, predicts y using multiple features.

## Worked example (OLAP + multivariate regression)
**OLAP:** Sales cube by (Time, City, Product). Slice Time=2026 gives all city/product sales for 2026. Roll-up City to Region sums city sales.

**Multivariate regression:**
Model: `Score = 20 + 5*StudyHours + 2*Attendance`
For StudyHours=6, Attendance=8: Score = 20 + 30 + 16 = **66**.

## Common mistakes
- Confusing slice (one dimension) with dice (multiple dimensions).
- Treating OLTP operational DB as the same as data warehouse.
- Forgetting intercept in multivariate regression.

## Practice ideas
1. Give one example each of roll-up, drill-down, slice, and dice.
2. Explain star schema in 3 lines.
3. Compute prediction from a multivariate regression equation.