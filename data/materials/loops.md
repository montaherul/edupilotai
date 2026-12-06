# Loops (for/while)

A loop repeats a block of code. Use a **for** loop when you know the sequence to walk through, and a **while** loop when you need to repeat until a condition changes. As with `if`, the loop body is marked by indentation.

## for and range

`range(stop)` produces whole numbers from `0` up to, but not including, `stop`. That is why `range(3)` gives three values: `0`, `1` and `2`.

```python
for i in range(3):
    print(i)
# 0
# 1
# 2
```

`range(start, stop)` includes the start and excludes the stop. A third argument is the step, so `range(2, 6, 2)` gives `2` and `4`.

```python
for n in range(2, 6, 2):
    print(n)
# 2
# 4
```

## while loops

A `while` loop keeps running as long as its condition is `True`. Something in the body must eventually change that condition, or the loop will never finish.

```python
total = 0
n = 1
while n <= 4:
    total += n
    n += 1
print(total)   # 10
```

Here `n` grows by one on every pass, so after adding `1 + 2 + 3 + 4` the condition becomes false and the loop stops. Forgetting `n += 1` is the classic infinite-loop mistake.

## break and continue

`continue` skips the rest of the current pass and moves to the next item. `break` leaves the loop immediately.

```python
for number in range(6):
    if number == 2:
        continue
    if number == 5:
        break
    print(number)
# 0
# 1
# 3
# 4
```

The value `2` is skipped, and reaching `5` ends the loop before `5` can be printed.

## Iterating over lists

A `for` loop can walk directly over the items of a list, so you rarely need to count positions by hand.

```python
fruits = ["apple", "banana", "cherry"]
for fruit in fruits:
    print(fruit.upper())
# APPLE
# BANANA
# CHERRY
```

When you do need the position as well, `enumerate()` supplies both the index and the item.

```python
for index, fruit in enumerate(["apple", "banana"]):
    print(index, fruit)
# 0 apple
# 1 banana
```

## Loop hygiene

Initialise any accumulator before the loop, keep the loop body focused, and avoid changing a list while iterating over it — build a new list instead. Use a clear loop variable name, and prefer `for` when the number of steps is known: it cannot run forever by accident.
