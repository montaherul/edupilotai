# What is Data Mining

Course: CSE-4877 Machine Learning and Data Mining | Chapter 1 | Topic id: what-is-data-mining

## Explanation

Data mining is the discovery of non-trivial, previously unknown, potentially useful patterns in large data sets. It is one step inside the wider knowledge-discovery process: select data, clean it, transform it, mine it, evaluate the patterns, then present them. A database query answers a question you already know how to ask; data mining finds a pattern you did not know to ask for. A pattern becomes knowledge only after it is evaluated on new data and explained in words a human can check.

## Worked example

A supermarket stores millions of baskets. Mining finds the association rule {diapers} -> {beer} with support 0.01 and confidence 0.7: 1% of baskets contain both, and 70% of baskets with diapers also contain beer. That is a candidate pattern, not yet a decision; a manager must test it before moving shelves.

## Common mistakes

- Calling a SQL report data mining.
- Trusting a pattern without evaluating it on fresh data.
- Forgetting that a strong association is not a cause.

## Practice ideas

1. Explain the difference between a query and a pattern in your own words.
2. List the six KDD steps and give one example input for each.
3. Find a news example of a mined pattern and say what evaluation it needs.
