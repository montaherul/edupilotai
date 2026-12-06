# Variables and Data Types

A **variable** is a name that refers to a value. You create one by writing a name, a single equals sign, and the value to store. Python works out the type for you, so there is no separate declaration step.

```python
name = "Ada"
age = 20
print(name, age)      # Ada 20
```

The `=` means "store the value on the right in the name on the left". It is not the same as `==`, which compares two values and returns `True` or `False`.

## The four basic types

Beginners meet four types first. An `int` is a whole number, a `float` is a number with a decimal point, a `str` is text inside quotes, and a `bool` is either `True` or `False`. Use `type()` to ask Python what type a value has.

```python
count = 3        # int: whole number
price = 4.5      # float: has a decimal point
title = "Hello"  # str: text in quotes
ready = True     # bool: True or False

for value in (count, price, title, ready):
    print(type(value).__name__)
# int
# float
# str
# bool
```

The type matters because it decides which operations are allowed. You can add two numbers, and you can join two strings with `+`, but you cannot add a string to a number.

## Converting between types

Conversion functions such as `int()`, `float()` and `str()` build a new value of the requested type when the conversion makes sense. This is common with input from a form, which always arrives as text.

```python
score = "95"
print(type(score).__name__)   # str
score = int(score)            # text becomes a number
print(score + 5)              # 100
```

Ask for something impossible, such as `int("hello")`, and Python raises a `ValueError`. Convert only text that really contains a number.

## Naming variables

A name may start with a letter or an underscore, and may then contain letters, digits and underscores. Spaces and punctuation are not allowed, keywords such as `for` are reserved, and names are case-sensitive: `Score` and `score` are different variables. The Python convention is `snake_case` with descriptive words.

```python
student_name = "Ada"
student_age = 20
print(student_name, student_age)   # Ada 20
```

## Reassignment

Variables can be updated at any time. The right-hand side is evaluated first, then the result is stored in the name.

```python
x = 10
x = x + 1
print(x)   # 11
```

This is why `x = x + 1` is valid even though it would be a false statement in mathematics. Read it as "replace the value of x with the old value plus one".
