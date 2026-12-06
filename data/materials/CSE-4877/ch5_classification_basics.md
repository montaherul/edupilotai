# Ch 5 — Classification Basics (Final)

## Key explanation
- **Classification:** supervised learning; predict class label from labeled data.
- **Decision tree induction:** split data by attributes to reduce impurity. ID3 uses entropy and information gain.
- **Entropy:** `H(S) = -Σ p_i log2(p_i)`.
- **Information Gain:** `Gain(S,A)=H(S)-Σ (|Sv|/|S|)H(Sv)`.
- **Bayes classification:** uses Bayes theorem `P(C|X)=P(X|C)P(C)/P(X)`. Naive Bayes assumes conditional independence of features.
- **Model evaluation:** confusion matrix, accuracy=(TP+TN)/total, precision=TP/(TP+FP), recall=TP/(TP+FN), F1=2PR/(P+R), holdout, cross-validation.

## Worked example (entropy/gain + Bayes)

### Entropy
Dataset: 9 Yes, 5 No (total 14).  
P(Yes)=9/14=0.643, P(No)=5/14=0.357  
H(S)= -0.643*log2(0.643) -0.357*log2(0.357)= -0.643*(-0.637) -0.357*(-1.485)=0.410+0.530=**0.940 bits**.

### Naive Bayes
P(Play=Yes)=9/14, P(Play=No)=5/14. For X=(Outlook=Sunny), suppose P(Sunny|Yes)=2/9, P(Sunny|No)=3/5.  
Score Yes = (2/9)*(9/14)=0.1429. Score No = (3/5)*(5/14)=0.2143.  
Normalize: P(No|X)=0.2143/(0.3572)=0.60, P(Yes|X)=0.40. **Predict No**.

## Common mistakes
- Using natural log when formula expects log2 (be consistent).
- Forgetting to weight child entropies by |Sv|/|S|.
- In Naive Bayes, normalizing incorrectly or ignoring prior.

## Practice ideas
1. Compute entropy for 6 positive, 4 negative.
2. Calculate precision, recall, F1 from TP=40, FP=10, FN=20, TN=30.
3. Apply Naive Bayes on a small 4-row dataset.