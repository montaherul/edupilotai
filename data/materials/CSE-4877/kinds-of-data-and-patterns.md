# Kinds of Data and Patterns

Course: CSE-4877 Machine Learning and Data Mining | Chapter 1 | Topic id: kinds-of-data-and-patterns

## Explanation

Mining works on several data shapes: relational tables (rows and columns), transactional baskets, data warehouses (subject-oriented histories), text, graphs and streams. The patterns sought are correspondingly different: association rules, classification models, clusters, outliers, sequences and frequent itemsets. Naming the data type first tells you which family of algorithms is legal.

## Worked example

A university table has columns student_id, GPA, attendance (relational data). A library of loan records is transactional data. Clustering students by study habits is legitimate; asking for an association rule on a single numeric column is not, because there are no items to co-occur.

## Common mistakes

- Applying a basket algorithm to a single continuous column.
- Mixing text and numeric data without cleaning.
- Assuming every pattern type suits every data set.

## Practice ideas

1. Classify five data sets you know by data type.
2. Match four pattern families to a suitable data set.
3. Write one sentence explaining why streams need different handling.
