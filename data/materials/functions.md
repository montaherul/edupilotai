# Functions

A function is a named, reusable block of code. Define one with `def name(parameters):` and run it by writing `name(arguments)`. Defining a function does not execute its body; the call does. Reuse removes duplication and lets you give a piece of logic a meaningful name.

```python
def greet(name):
    print("Hello, " + name + "!")

greet("Ada")
# Hello, Ada!
```

Here `name` is a parameter in the definition and `"Ada"` is the argument supplied at the call. You can call the same function many times with different arguments.

## Parameters and arguments

A function can take several parameters, separated by commas. Values are passed in position, so the order matters.

```python
def describe(animal, sound):
    print(animal + " says " + sound)

describe("dog", "woof")
describe("cat", "meow")
# dog says woof
# cat says meow
```

## return versus print

`print()` writes text to the screen for a human to read. `return` sends a value back to the caller so the program can keep using it. A function without an explicit `return` gives back `None`.

```python
def add(a, b):
    return a + b

result = add(2, 3)
print(result)        # 5
print(add(4, 5))     # 9
```

```python
def no_return(value):
    print("inside", value)

print(no_return(1))
# inside 1
# None
```

The `None` appears because `no_return()` finished without returning anything. Prefer `return` for values you may want to test or reuse.

## Local scope

Variables created inside a function are **local**: they exist only during that call. Reusing an outside name inside a function creates a separate variable, so the outside value is unchanged.

```python
x = 10

def change(x):
    x = x + 5
    return x

print(change(x))   # 15
print(x)           # 10
```

This isolation makes functions predictable: their behaviour depends on their arguments rather than on hidden state elsewhere in the program.

## Default arguments

A parameter can have a default value, making the argument optional. The default is used only when the caller leaves that argument out.

```python
def power(value, exponent=2):
    return value ** exponent

print(power(3))       # 9
print(power(3, 3))    # 27
```

Put parameters with defaults after required parameters, otherwise Python cannot match the arguments correctly.

## Docstrings

A docstring is a string as the first statement of a function. It documents the purpose of the function and is available through `help()`.

```python
def celsius_to_fahrenheit(celsius):
    """Convert a Celsius temperature to Fahrenheit."""
    return celsius * 9 / 5 + 32

print(celsius_to_fahrenheit(100))   # 212.0
```

Short, clear docstrings make a function easy to reuse later.
