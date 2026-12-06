# Backpropagation

Course: CSE-4877 Machine Learning and Data Mining | Chapter 6 | Topic id: backpropagation

## Explanation

Backpropagation computes the gradient of a loss with respect to every weight by applying the chain rule backwards through the network. Each weight is then moved a small step against its gradient: w_new = w - learning_rate * dL/dw. The learning rate controls step size.

## Worked example

One neuron: x=1, w=0.5, b=0, target=1, learning rate=0.1. Output y = sigmoid(0.5) about 0.622. Using dL/dw = (y - target)*y*(1-y)*x gives about -0.0888, so w_new = 0.5 - 0.1*(-0.0888) about 0.5089: the weight rises because the output was too low.

## Common mistakes

- Forgetting to multiply by the sigmoid derivative.
- Using a learning rate so large the loss oscillates.
- Believing backpropagation changes the activation function.

## Practice ideas

1. Repeat the update with learning rate 0.5.
2. List the forward and backward steps in order.
3. Explain what happens with a tiny learning rate.
