# Conditionals (if/else)

A conditional lets a program choose between paths. The `if` branch runs when its condition is `True`. An optional `elif` checks another possibility, and an optional `else` catches everything left over. Only one branch of an `if`/`elif`/`else` chain runs.

```python
score = 72
if score >= 60:
    print("Pass")
else:
    print("Try again")
# Pass
```

Every header ends with a colon, and the lines that belong to the branch are indented. Four spaces is the convention. Indentation is not decoration in Python: it is the syntax that defines which lines belong to which branch.

## Comparison operators

Conditions usually compare values. Use `==` for equality and `!=` for inequality; use `>`, `<`, `>=` and `<=` for ordering. Be careful not to write `=` when you mean `==` — a single `=` assigns, it does not compare.

```python
a = 5
print(a == 5)    # True
print(a != 5)    # False
print(a < 10)    # True
print(a >= 5)    # True
```

## Logical operators

Combine conditions with `and` (both must be true), `or` (at least one must be true) and `not` (flips true and false).

```python
age = 20
has_ticket = True
if age >= 18 and has_ticket:
    print("Entry allowed")
if not has_ticket or age < 18:
    print("Entry denied")
# Entry allowed
```

The second condition is `False` here, so that branch is skipped. Parentheses can make longer expressions easier to read and remove any doubt about which operator binds first.

## elif for several outcomes

Use `elif` when you have more than two outcomes. Python checks the branches from top to bottom and stops at the first true one, so put the most specific tests first.

```python
temp = 30
if temp > 35:
    print("Hot")
elif temp > 25:
    print("Warm")
else:
    print("Cool")
# Warm
```

Even though `30` is not greater than `35`, the `elif` gets a chance because the first test was false. A chain of separate `if` statements would check every test instead.

## Nested conditions

An `if` block may contain another `if`. Each level adds another indent, and the inner test runs only when the outer one passed.

```python
number = 7
if number > 0:
    if number % 2 == 0:
        print("positive even")
    else:
        print("positive odd")
else:
    print("not positive")
# positive odd
```

The expression `number % 2` is the remainder after division by two, so it is zero for even numbers. Nesting is useful, but a flat `elif` chain is often clearer when you only need one decision.
