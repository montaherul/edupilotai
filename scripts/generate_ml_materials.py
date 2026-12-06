"""Generate the starter CSE-4877 topic materials.

Run from the project folder:  python scripts/generate_ml_materials.py
The files are plain markdown so the dynamic course engine can index them
per course in Chroma. Re-running only overwrites these generated starters.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "materials" / "CSE-4877"

# slug, chapter, title, explanation, worked example, common mistakes, practice ideas
TOPICS = [
    ("what-is-data-mining", 1, "What is Data Mining",
     "Data mining is the discovery of non-trivial, previously unknown, potentially useful patterns in large data sets. It is one step inside the wider knowledge-discovery process: select data, clean it, transform it, mine it, evaluate the patterns, then present them. A database query answers a question you already know how to ask; data mining finds a pattern you did not know to ask for. A pattern becomes knowledge only after it is evaluated on new data and explained in words a human can check.",
     "A supermarket stores millions of baskets. Mining finds the association rule {diapers} -> {beer} with support 0.01 and confidence 0.7: 1% of baskets contain both, and 70% of baskets with diapers also contain beer. That is a candidate pattern, not yet a decision; a manager must test it before moving shelves.",
     ["Calling a SQL report data mining.", "Trusting a pattern without evaluating it on fresh data.", "Forgetting that a strong association is not a cause."],
     ["Explain the difference between a query and a pattern in your own words.", "List the six KDD steps and give one example input for each.", "Find a news example of a mined pattern and say what evaluation it needs."]),
    ("kinds-of-data-and-patterns", 1, "Kinds of Data and Patterns",
     "Mining works on several data shapes: relational tables (rows and columns), transactional baskets, data warehouses (subject-oriented histories), text, graphs and streams. The patterns sought are correspondingly different: association rules, classification models, clusters, outliers, sequences and frequent itemsets. Naming the data type first tells you which family of algorithms is legal.",
     "A university table has columns student_id, GPA, attendance (relational data). A library of loan records is transactional data. Clustering students by study habits is legitimate; asking for an association rule on a single numeric column is not, because there are no items to co-occur.",
     ["Applying a basket algorithm to a single continuous column.", "Mixing text and numeric data without cleaning.", "Assuming every pattern type suits every data set."],
     ["Classify five data sets you know by data type.", "Match four pattern families to a suitable data set.", "Write one sentence explaining why streams need different handling."]),
    ("technologies-used", 1, "Technologies Used",
     "A mining system combines several tools: a database or warehouse to store data, OLAP tools for fast aggregation, statistics and machine learning to build models, visualisation to inspect results, and parallel or cloud computing when the data is large. No single tool does the whole job. The pipeline matters more than any one algorithm.",
     "A retail pipeline: A local DB stores transactions, a SQL query aggregates sales by region, a clustering algorithm groups stores, a chart shows the clusters, and a report records the decision. Each stage has a distinct job and a distinct failure mode.",
     ["Believing the model alone is the system.", "Skipping visual inspection of results.", "Using a cluster plot as if it were a test set."],
     ["Draw the pipeline for a small project you know.", "Name one tool for storage, one for computing and one for display.", "Explain where evaluation belongs in the pipeline."]),
    ("applications", 1, "Applications",
     "Data mining appears in retail basket analysis, banking fraud detection, healthcare risk prediction, web recommendation, manufacturing fault detection and education analytics. In every case the mined pattern supports a human decision; it does not make the decision by itself. Being able to name the decision and the cost of a wrong answer is part of a good answer in an exam.",
     "A bank scores each transaction. A high-risk flag does not block the payment automatically: an analyst reviews it, because a false positive costs a customer relationship. The model supplies a score, not a verdict.",
     ["Claiming a model is accurate without saying on what data.", "Ignoring the cost of false positives.", "Presenting a demo as a deployed system."],
     ["Pick two applications and name the decision each supports.", "For each, state one costly error and who checks it.", "Write a two-line disclaimer suitable for a report."]),
    ("major-issues", 1, "Major Issues",
     "The recurring issues are scalability, noisy or missing data, privacy, interpretability, bias and overfitting. A pattern that fits the training rows perfectly may fail tomorrow; a model may also encode bias present in the data. Reporting limitations alongside results is a sign of competence, not weakness.",
     "A model trained on weekday sales is used on a holiday and fails: the training data never contained holiday behaviour. The limitation is in the data, not in the arithmetic of the algorithm.",
     ["Treating missing values as if they were zero without checking.", "Reporting accuracy only, with no baseline.", "Assuming the model is fair because it is automated."],
     ["List three issues and one mitigation for each.", "Explain overfitting in two sentences.", "Write a limitations paragraph for a small project."]),
    ("attribute-types", 2, "Attribute Types",
     "Attributes are nominal (names with no order), binary (two values), ordinal (ordered categories with uneven gaps) or numeric (interval or ratio, where differences and sometimes ratios are meaningful). They can also be discrete or continuous. The attribute type decides which statistics and which distance measure are valid.",
     "For a student record: department is nominal, pass/fail is binary, grade letter is ordinal, and marks out of 100 are numeric. Averaging grade letters is meaningless; averaging marks is fine. Encoding A=4, B=3 creates a convenience, not a true unit.",
     ["Treating ordinal codes as equally spaced numbers.", "Computing a mean of nominal values.", "Using Euclidean distance on mixed raw scales."],
     ["Classify ten attributes from a data set.", "Explain why 1=small, 2=medium, 3=large is ordinal.", "Choose a valid summary statistic for each type."]),
    ("basic-statistics", 2, "Basic Statistics",
     "The mean is the sum divided by the count; the median is the middle value after sorting; the mode is the most frequent value. Variance measures average squared spread around the mean and the standard deviation is its square root. Percentiles describe position. Use the median when a few extreme values would distort the mean.",
     "For 2, 4, 6, 8, 10: mean = 30/5 = 6. Squared deviations are 16, 4, 0, 4, 16, so population variance = 40/5 = 8 and standard deviation = sqrt(8) about 2.83. The median is 6.",
     ["Using the mean with a severe outlier and not saying so.", "Confusing variance with standard deviation.", "Forgetting to sort before taking the median."],
     ["Compute mean, median and mode for a small sample.", "Recalculate the mean after adding 100 and explain the change.", "State when the median is preferable."]),
    ("five-number-summary", 2, "Five-Number Summary",
     "The five-number summary is minimum, first quartile Q1, median Q2, third quartile Q3 and maximum. The interquartile range IQR = Q3 - Q1 describes the spread of the middle half of the data and is resistant to outliers. It is the basis of the box plot.",
     "For 1, 2, 3, 4, 5, 6, 7, 8: min = 1, Q1 = 2.5, median = 4.5, Q3 = 6.5, max = 8, so IQR = 4. Half the observations lie between 2.5 and 6.5.",
     ["Different quartile conventions give slightly different Q1/Q3; state the one used.", "Mixing up IQR with the full range.", "Drawing a box plot without sorted data."],
     ["Find the five-number summary of ten marks.", "Draw a box plot by hand from it.", "Compare IQR and range for a data set with one outlier."]),
    ("outliers", 2, "Outliers",
     "An outlier is an observation far from the rest. Two simple detectors are the IQR rule (below Q1 - 1.5*IQR or above Q3 + 1.5*IQR) and the z-score (|z| > 3). An outlier may be a genuine rare event, a measurement error or a new behaviour; investigate before deleting it.",
     "For 10, 11, 12, 12, 13, 14, 100: Q1 = 11, Q3 = 14, IQR = 3, upper fence = 14 + 4.5 = 18.5. The value 100 is flagged. It might be a data-entry error, so it is checked, not silently dropped.",
     ["Deleting every flagged point automatically.", "Using a z-score when the mean is already distorted.", "Calling an outlier a mistake without evidence."],
     ["Apply the IQR rule to a small sample.", "Compute a z-score for the same point.", "Write two possible explanations for one outlier."]),
    ("histogram-vs-bar-chart", 2, "Histogram vs Bar Chart",
     "A histogram displays the distribution of one numeric variable by grouping values into bins; adjacent bars touch because the axis is continuous. A bar chart displays counts for separate categorical groups; gaps between bars remind you the categories are not ordered numerically. Choosing the wrong one hides the shape of the data.",
     "Marks 0-100 are shown in bins 0-19, 20-39, ... with touching bars to reveal a peak near 70. Pass/fail categories use two separated bars. A histogram of department codes would be meaningless.",
     ["Using a bar chart for binned numeric data and calling it a histogram.", "Choosing so many bins that no shape appears.", "Labelling a histogram axis as categories."],
     ["Sketch a histogram for a skewed variable.", "Sketch a bar chart for a categorical variable.", "Explain what bin width does to the picture."]),
    ("qq-plot", 2, "QQ Plot",
     "A quantile-quantile plot compares the sorted values of a sample with the quantiles of a reference distribution, usually the normal distribution. Points close to the straight reference line suggest the reference is plausible; systematic curves suggest skewness or heavy tails. It is a visual check, not a proof.",
     "Twenty sample means are plotted against normal quantiles. The middle points lie on the line but both ends bend away, indicating heavier tails than normal. The analyst reports this before using a method that assumes normality.",
     ["Claiming normality because most points are near the line.", "Using raw data when the theory concerns sample means.", "Ignoring a clear curved pattern."],
     ["Describe what an S-shaped QQ plot means.", "Generate normal data and see the line shape.", "State one action when tails deviate."]),
    ("similarity-and-dissimilarity", 2, "Similarity and Dissimilarity",
     "Similarity is a number that is larger when objects are more alike; dissimilarity (often a distance) is smaller when they are more alike. A useful distance is non-negative, symmetric, zero only for identical objects and obeys the triangle inequality. Transforming or scaling attributes changes the measure and therefore the clusters.",
     "Two students with marks (80, 70) and (82, 69) are more similar than either is to (20, 30). If attendance is measured in percent and marks in thousands, scaling is required or attendance will be ignored.",
     ["Using raw units with very different ranges.", "Assuming any arbitrary formula is a metric.", "Confusing high distance with high similarity."],
     ["Check the four metric properties for Manhattan distance.", "Compute similarity as 1/(1+distance).", "Explain why scaling changes neighbours."]),
    ("euclidean-and-manhattan-distance", 2, "Euclidean and Manhattan Distance",
     "Euclidean distance is the square root of the sum of squared differences; Manhattan distance is the sum of absolute differences. Euclidean follows straight-line geometry, Manhattan follows axis-aligned city blocks. For high-dimensional or noisy data, Manhattan is often more robust.",
     "For A(1,2) and B(4,6): Euclidean = sqrt(3^2 + 4^2) = 5; Manhattan = 3 + 4 = 7. With C(2,2), the distance matrix is d(A,B)=5, d(A,C)=1, d(B,C)=sqrt(17) about 4.12 (Euclidean); Manhattan gives 5, 1 and 6 respectively.",
     ["Forgetting the square root in Euclidean distance.", "Squaring terms in Manhattan distance.", "Mixing the two measures inside one distance matrix."],
     ["Compute both distances for three 2D points.", "Build the full 3x3 distance matrix.", "Explain which measure a grid city would use."]),
    ("normalization-0-1", 3, "Normalization (0-1)",
     "Min-max normalization maps a value x to (x - min) / (max - min), placing every attribute in [0, 1]. It is essential when attributes have different units, otherwise a large-scale attribute dominates distance or gradient-based learning. Keep the min and max from training data and reuse them on new data.",
     "Marks range from 50 to 90. A mark of 65 becomes (65-50)/(90-50) = 15/40 = 0.375. A mark of 90 becomes 1 and 50 becomes 0. If a later student scores 95 and you re-fit the range, earlier stored values no longer mean the same thing.",
     ["Fitting the range again on test data.", "Dividing by zero when min equals max.", "Assuming normalization changes the ordering (it does not)."],
     ["Normalize five values by hand.", "Explain what happens when a new value exceeds the stored max.", "Compare min-max with z-score scaling."]),
    ("linear-regression-worked-examples", 3, "Linear Regression Worked Examples",
     "Simple linear regression fits y = w*x + b by least squares, minimising the sum of squared errors. The slope is the covariance of x and y divided by the variance of x; the intercept makes the line pass through the means. Regression predicts a number, unlike classification which predicts a label.",
     "For (1,2), (2,4), (3,5), (4,7): mean x = 2.5, mean y = 4.5. Sum of (x-mean)(y-mean) = 8, sum of (x-mean)^2 = 5, so w = 1.6 and b = 4.5 - 1.6*2.5 = 0.5. At x = 5 the prediction is 1.6*5 + 0.5 = 8.5.",
     ["Swapping slope and intercept.", "Extrapolating far beyond the observed x range.", "Reading correlation as causation."],
     ["Repeat the worked example with one point changed.", "Plot the data and the fitted line.", "State why squaring the errors is convenient."]),
    ("error-calculation", 3, "Error Calculation",
     "MAE is the mean of absolute errors, MSE the mean of squared errors and RMSE the square root of MSE. MSE and RMSE punish large mistakes more heavily; MAE is easier to explain. Always compare an error with a simple baseline such as predicting the mean.",
     "Actual 2, 5, 8 versus predicted 3, 5, 7 gives errors 1, 0, -1. MAE = 2/3 about 0.667; MSE = (1+0+1)/3 about 0.667; RMSE = sqrt(0.667) about 0.816. A baseline that always predicts the mean 5 has MAE = 2, so the model helps on this tiny sample.",
     ["Forgetting to take the square root for RMSE.", "Reporting MAE and MSE as the same quantity.", "Comparing errors from different data sets without a baseline."],
     ["Compute all three measures for four predictions.", "Show which measure changes most when one error doubles.", "Explain why RMSE has the same unit as y."]),
    ("data-warehouse-basics", 4, "Data Warehouse Basics",
     "A data warehouse is subject-oriented, integrated, time-variant and non-volatile. It stores historical data from many sources in a consistent schema so analytical queries do not disturb operational systems. Fact tables hold measurements; dimension tables hold the context such as time, product and region.",
     "A sales warehouse has a fact table with columns time_key, product_key, region_key and amount. The time dimension lets a manager compare this quarter with the same quarter last year, something the live ordering system was never designed to answer quickly.",
     ["Treating a warehouse as a backup copy of one database.", "Mixing operational updates into analytical tables.", "Ignoring inconsistent codes from source systems."],
     ["Name the four defining properties and give an example of each.", "Sketch one fact table and two dimensions.", "Explain why history is kept."]),
    ("data-cube-and-olap-operations", 4, "Data Cube and OLAP Operations",
     "A data cube views measures such as sales along several dimensions such as time, product and region. OLAP operations include roll-up (aggregate to a higher level), drill-down (split further), slice (fix one dimension), dice (select on several) and pivot (reorient the cube).",
     "With dimensions time = Q1..Q4 and region = North/South, a slice fixes time = Q2. A roll-up turns monthly values into quarterly totals; a drill-down on Q2 reveals April, May and June. A pivot swaps region and time on the two visible axes.",
     ["Confusing slice with roll-up.", "Assuming a cube stores every aggregate forever.", "Forgetting which measure is being aggregated."],
     ["Describe one roll-up and one drill-down on a sales cube.", "Give a slice and a dice example.", "Explain what pivot changes for a reader."]),
    ("warehouse-design", 4, "Warehouse Design",
     "Star schema places one fact table at the centre linked directly to dimension tables; snowflake normalises dimensions into further tables. Star schemas are simpler and usually faster for common queries; snowflake saves space at the cost of more joins. Slowly changing dimensions record how descriptive attributes change over time.",
     "A product moves from category A to B in June. A Type 2 dimension keeps two rows for the product with valid_from and valid_to dates, so old sales still join to category A. Overwriting the single row would silently rewrite history.",
     ["Snowflaking every dimension by habit.", "Overwriting dimension history.", "Choosing keys that change when descriptions change."],
     ["Draw a star schema for a small sales case.", "State when a snowflake is worth the joins.", "Explain Type 1 versus Type 2 dimension handling."]),
    ("multivariate-linear-regression", 4, "Multivariate Linear Regression",
     "Multiple linear regression models y = b0 + b1*x1 + b2*x2 + ... + e. Each coefficient is the expected change in y for a one-unit change in that predictor while the others are held fixed. Fitting chooses coefficients that minimise squared error, usually by solving the normal equations or by gradient descent.",
     "Suppose y = 2 + 3*x1 - 1.5*x2. For x1 = 4 and x2 = 2, prediction = 2 + 12 - 3 = 11. Increasing x1 by 1 at fixed x2 adds 3; increasing x2 by 1 at fixed x1 subtracts 1.5.",
     ["Reading a coefficient while another variable also changes.", "Forgetting the intercept in the prediction.", "Assuming a large coefficient always means a more important predictor when scales differ."],
     ["Predict three cases from a given equation.", "Interpret each coefficient in one sentence.", "Explain why standardised predictors help comparison."]),
    ("classification-concepts", 5, "Classification Concepts",
     "Classification is supervised learning with a categorical target: the model learns from labelled examples and predicts a class for a new case. Data is split into training, validation and test sets so evaluation uses unseen examples. Accuracy alone can mislead when classes are imbalanced.",
     "A spam filter learns from labelled messages. If only 2% of messages are spam, a model that always says 'not spam' is 98% accurate but useless. Precision, recall and the confusion matrix tell the real story.",
     ["Evaluating on the training set.", "Ignoring class imbalance.", "Treating a probability as a certainty."],
     ["Explain supervised versus unsupervised in one sentence.", "Build a small confusion matrix by hand.", "State why a hold-out set is needed."]),
    ("decision-tree-induction", 5, "Decision Tree Induction",
     "A decision tree splits the feature space by asking tests in sequence. ID3 chooses the attribute with the highest information gain, where gain = entropy(parent) - weighted entropy(children). Entropy = -sum p*log2(p). Gini impurity is an alternative split criterion used by CART.",
     "Six records have 4 yes and 2 no: entropy = -(4/6)log2(4/6) - (2/6)log2(2/6) about 0.918. Splitting on Outlook gives Sunny (1 yes, 2 no) entropy 0.918, Overcast (2 yes, 0 no) entropy 0, Rain (1 yes, 0 no) entropy 0. Weighted child entropy = (3/6)*0.918 = 0.459, so gain = 0.459.",
     ["Using gain ratio when the prompt asks for information gain.", "Forgetting to weight child entropies.", "Growing a tree until every leaf is pure, then wondering why it overfits."],
     ["Recompute the example with the counts swapped.", "Calculate entropy for a perfectly pure node.", "Explain one stopping rule to prevent overfitting."]),
    ("bayes-classification", 5, "Bayes Classification",
     "Bayes classification picks the class with the largest posterior probability, computed with Bayes' theorem from a prior and a likelihood. With several independent attributes the naive Bayes version multiplies the likelihoods. Comparing unnormalised scores is enough to decide the class.",
     "P(Yes)=0.6, P(No)=0.4, P(Sunny|Yes)=0.2, P(Sunny|No)=0.6. Unnormalised: Yes = 0.6*0.2 = 0.12, No = 0.4*0.6 = 0.24, so predict No. After normalising by 0.36 the posteriors are about 0.33 and 0.67.",
     ["Ignoring the prior.", "Assuming independence without saying so.", "Forgetting to compare scores for the same evidence."],
     ["Repeat the example with a different prior.", "Compute a posterior with two attributes.", "Explain why zero likelihood needs smoothing."]),
    ("model-evaluation-and-selection", 5, "Model Evaluation and Selection",
     "Evaluation uses a held-out test set or k-fold cross-validation. A confusion matrix records true/false positives and negatives; precision = TP/(TP+FP), recall = TP/(TP+FN), and F1 is their harmonic mean. Select a model by validation performance, then report once on the test set.",
     "A classifier reports TP=30, FP=10, FN=5. Precision = 30/40 = 0.75; recall = 30/35 about 0.857; F1 = 2*0.75*0.857/(0.75+0.857) about 0.80. If the cost of a missed case is high, recall matters more than precision.",
     ["Tuning on the test set.", "Reporting only accuracy on an imbalanced problem.", "Forgetting the cost context when choosing a threshold."],
     ["Compute all metrics from a small confusion matrix.", "Explain cross-validation in three steps.", "Choose a metric for a fraud detector and justify it."]),
    ("ensemble-methods", 6, "Ensemble Methods",
     "An ensemble combines several models to reduce error. Bagging trains models on bootstrap samples and averages them to reduce variance; boosting trains sequentially, focusing on earlier mistakes, to reduce bias; random forests add random feature selection to bagged trees. Voting combines diverse classifiers.",
     "Three classifiers vote A, A, B on a case; majority gives A. If one is far more accurate, weighted voting is safer. A forest of 100 deep trees usually beats a single deep tree because the averaged errors cancel.",
     ["Assuming more models always help.", "Using strongly correlated base learners.", "Forgetting that boosting can overfit noisy labels."],
     ["Build a voting example with four classifiers.", "Explain bagging versus boosting in two lines.", "State why diversity matters."]),
    ("backpropagation", 6, "Backpropagation",
     "Backpropagation computes the gradient of a loss with respect to every weight by applying the chain rule backwards through the network. Each weight is then moved a small step against its gradient: w_new = w - learning_rate * dL/dw. The learning rate controls step size.",
     "One neuron: x=1, w=0.5, b=0, target=1, learning rate=0.1. Output y = sigmoid(0.5) about 0.622. Using dL/dw = (y - target)*y*(1-y)*x gives about -0.0888, so w_new = 0.5 - 0.1*(-0.0888) about 0.5089: the weight rises because the output was too low.",
     ["Forgetting to multiply by the sigmoid derivative.", "Using a learning rate so large the loss oscillates.", "Believing backpropagation changes the activation function."],
     ["Repeat the update with learning rate 0.5.", "List the forward and backward steps in order.", "Explain what happens with a tiny learning rate."]),
    ("svm", 6, "SVM",
     "A support vector machine chooses the separating hyperplane with the largest margin between classes. Only the nearest points, the support vectors, determine the boundary. A kernel such as the RBF maps data into a higher-dimensional space so a non-linear boundary becomes linear there.",
     "Points (1,1) and (2,2) are class +; (0,0) and (-1,-1) are class -. A line midway between the closest pairs separates them with the widest gap. If a curved boundary is needed, an RBF kernel creates it without explicitly listing the new coordinates.",
     ["Assuming every training point supports the boundary.", "Using a kernel without scaling features.", "Confusing margin with distance to the origin."],
     ["Sketch a maximum-margin line for four points.", "State what changing C does.", "Explain the kernel trick in one sentence."]),
    ("lazy-learners-k-nn", 6, "Lazy Learners / k-NN",
     "A lazy learner stores the training examples and does little work until a query arrives. k-nearest neighbours finds the k closest stored points and returns the majority class (or an averaged value for regression). The choice of k and the distance measure control the result.",
     "Query (2,2) with k=3. Distances: to (1,2)=1 label A, to (3,3)=1.414 label A, to (2,4)=2 label B. Majority is A. With k=1 the same answer comes from the single closest neighbour, but it is less stable.",
     ["Choosing k without validation.", "Using a raw distance on unscaled attributes.", "Forgetting to handle ties."],
     ["Classify a new point with k=3 and k=5.", "Observe what an outlier neighbour changes.", "State one advantage of lazy learning."]),
    ("clustering-concepts", 7, "Clustering Concepts",
     "Clustering is unsupervised: no labels are given. A good grouping has high similarity inside a cluster and low similarity between clusters. Different algorithms define 'similar' differently, so the same data can support several valid clusterings; a domain check decides which is useful.",
     "Students can be grouped by marks only, by study hours only, or by both. The first two groupings may disagree. Neither is 'the truth' until someone states what the clusters are for.",
     ["Claiming one clustering is objectively correct.", "Using labels to evaluate a clustering without saying so.", "Ignoring feature scaling."],
     ["Propose two clusterings of the same data.", "State a validity check that uses no labels.", "Explain why scaling matters here."]),
    ("partitioning-k-means", 7, "Partitioning / k-means",
     "K-means partitions data into k clusters by alternating two steps: assign each point to the nearest centre, then move each centre to the mean of its assigned points. It minimises within-cluster sum of squares but can stop at a local minimum, so multiple initialisations are used.",
     "One-dimensional points 1, 2, 8, 9 with initial centres 1 and 8. Assignment: {1,2} and {8,9}. New centres: 1.5 and 8.5. Error = (1-1.5)^2 + (2-1.5)^2 + (8-8.5)^2 + (9-8.5)^2 = 1.0; no point changes cluster, so it has converged.",
     ["Choosing k without a check such as the elbow method.", "Running it once with a bad initialisation.", "Applying it to categorical attributes."],
     ["Run one more k-means iteration by hand.", "Compute SSE for a different initialisation.", "Explain what the elbow plot shows."]),
    ("hierarchical-clustering", 7, "Hierarchical Clustering",
     "Hierarchical clustering builds a tree of nested groups without choosing k in advance. Agglomerative methods start with one point per cluster and repeatedly merge the closest pair; divisive methods split from the top. Single, complete and average linkage define 'closest' differently, and a dendrogram shows the merge history.",
     "With points at 1, 2, 5, 9 and single linkage, merge 1 and 2 first (gap 1), then 5 (gap 3), then 9 (gap 4). Cutting the dendrogram at a gap of 2 gives two clusters: {1,2} and {5,9}. Complete linkage would join {1,2} with 5 at gap 4 instead.",
     ["Cutting a dendrogram without explaining the cut.", "Forgetting that linkage changes the tree.", "Assuming hierarchical methods scale like k-means."],
     ["Draw a dendrogram for four points.", "Compare single and complete linkage.", "State one advantage over k-means."]),
    ("density-based-clustering", 7, "Density-Based Clustering",
     "DBSCAN groups points by density instead of distance to a centre. Parameters eps (neighbourhood radius) and minPts define core points, border points and noise. It finds arbitrarily shaped clusters and explicitly labels outliers, but it struggles when clusters have very different densities.",
     "On a line with points 1, 2, 3, 4, 8, 9, 20 and eps=1.1, minPts=3, points 1-4 form a dense core cluster, 8-9 are a border pair, and 20 is noise. K-means would force all of them into k groups and mislabel 20.",
     ["Setting eps without looking at a k-distance plot.", "Expecting border points to be core points.", "Using DBSCAN when densities differ widely."],
     ["Label core, border and noise in a small example.", "Explain what minPts changes.", "Compare DBSCAN with k-means on an outlier."]),
]


def render(entry: tuple) -> str:
    slug, chapter, title, explanation, worked, mistakes, practices = entry
    lines = [
        f"# {title}",
        "",
        f"Course: CSE-4877 Machine Learning and Data Mining | Chapter {chapter} | Topic id: {slug}",
        "",
    ]
    if chapter == 4:
        lines += ["Chapter 4 context: data warehouse and OLAP.", ""]
    lines += [
        "## Explanation",
        "",
        explanation,
        "",
        "## Worked example",
        "",
        worked,
        "",
        "## Common mistakes",
        "",
    ]
    lines.extend(f"- {item}" for item in mistakes)
    lines += ["", "## Practice ideas", ""]
    lines.extend(f"{i}. {item}" for i, item in enumerate(practices, start=1))
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for entry in TOPICS:
        slug = entry[0]
        (OUT / f"{slug}.md").write_text(render(entry), encoding="utf-8")
    print(f"Wrote {len(TOPICS)} topic materials to {OUT}")


if __name__ == "__main__":
    main()
