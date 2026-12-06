# Decision Tree Induction

Course: CSE-4877 Machine Learning and Data Mining | Chapter 5 | Topic id: decision-tree-induction

## Explanation

A decision tree splits the feature space by asking tests in sequence. ID3 chooses the attribute with the highest information gain, where gain = entropy(parent) - weighted entropy(children). Entropy = -sum p*log2(p). Gini impurity is an alternative split criterion used by CART.

## Worked example

Six records have 4 yes and 2 no: entropy = -(4/6)log2(4/6) - (2/6)log2(2/6) about 0.918. Splitting on Outlook gives Sunny (1 yes, 2 no) entropy 0.918, Overcast (2 yes, 0 no) entropy 0, Rain (1 yes, 0 no) entropy 0. Weighted child entropy = (3/6)*0.918 = 0.459, so gain = 0.459.

## Common mistakes

- Using gain ratio when the prompt asks for information gain.
- Forgetting to weight child entropies.
- Growing a tree until every leaf is pure, then wondering why it overfits.

## Practice ideas

1. Recompute the example with the counts swapped.
2. Calculate entropy for a perfectly pure node.
3. Explain one stopping rule to prevent overfitting.
