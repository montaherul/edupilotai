# Data Warehouse Basics

Course: CSE-4877 Machine Learning and Data Mining | Chapter 4 | Topic id: data-warehouse-basics

Chapter 4 context: data warehouse and OLAP.

## Explanation

A data warehouse is subject-oriented, integrated, time-variant and non-volatile. It stores historical data from many sources in a consistent schema so analytical queries do not disturb operational systems. Fact tables hold measurements; dimension tables hold the context such as time, product and region.

## Worked example

A sales warehouse has a fact table with columns time_key, product_key, region_key and amount. The time dimension lets a manager compare this quarter with the same quarter last year, something the live ordering system was never designed to answer quickly.

## Common mistakes

- Treating a warehouse as a backup copy of one database.
- Mixing operational updates into analytical tables.
- Ignoring inconsistent codes from source systems.

## Practice ideas

1. Name the four defining properties and give an example of each.
2. Sketch one fact table and two dimensions.
3. Explain why history is kept.
