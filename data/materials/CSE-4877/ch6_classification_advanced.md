# Ch 6 — Classification Advanced (Final)

## Key explanation
- **Ensemble methods:** combine multiple models for better accuracy.
  - **Bagging:** bootstrap samples, train models independently, vote/average. Reduces variance.
  - **Boosting:** train sequentially, focus on previous errors (AdaBoost idea).
  - **Random Forest:** bagging + random feature subset per split.
- **Backpropagation:** neural network training. Forward pass computes output; compute error/loss; backward pass propagates gradients; update weights `w = w - η * ∂E/∂w`.
- **SVM:** finds hyperplane with maximum margin. Support vectors are closest points. Kernel can handle non-linear separation.
- **Lazy learners / k-NN:** no explicit training model; classify by k nearest neighbors (distance + majority vote).

## Worked example (k-NN)
Points: A(1,1,Class=Red), B(2,2,Red), C(4,4,Blue), D(5,5,Blue). Query Q(3,3), k=3.
Distances from Q:
- d(Q,A)=sqrt((2)^2+(2)^2)=2.828
- d(Q,B)=sqrt((1)^2+(1)^2)=1.414
- d(Q,C)=sqrt((-1)^2+(-1)^2)=1.414
- d(Q,D)=sqrt((-2)^2+(-2)^2)=2.828

Nearest 3: B(1.414,Red), C(1.414,Blue), A(2.828,Red). Majority = Red. **Predict Red**.

## Common mistakes
- Choosing k too small (noise) or too large (over-smoothing).
- Forgetting feature scaling before k-NN/SVM.
- Confusing bagging (parallel) with boosting (sequential).

## Practice ideas
1. Classify a point using k-NN with k=3 and given coordinates.
2. Explain difference between bagging and boosting.
3. In one line, what is a support vector?